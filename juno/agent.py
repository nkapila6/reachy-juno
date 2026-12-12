# The brain: one worker thread takes events off an inbox and handles them in order,
# so Juno never talks over itself.
import json
import logging
import queue
import random
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

from juno import config, openrouter, prompts, tools
from juno.vad import Vad

log = logging.getLogger(__name__)

WAKE = re.compile(r"\bjun(o|eau)\b", re.I)  # STT sometimes spells it Juneau
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
FOLLOWUP_S = 10.0  # after Juno speaks, it hears the room without needing its name
OVERHEARD_S = 30.0  # lines without "Juno" this recent get passed along when someone does call it
HISTORY_TURNS = 10
MAX_TOOL_ROUNDS = 6
EARLY_S = 0.4  # send the clip off after this much quiet; the full second still decides


class Agent:
    def __init__(self, audio, motion):
        self.audio = audio
        self.motion = motion
        self.inbox = queue.Queue()
        self.vad = Vad(audio.in_rate, config.VAD_THRESHOLD, end_s=1.0,
                       early_s=EARLY_S if config.LLM_HEARS else None)  # 0.7 cut people off mid-thought
        self.history = deque(maxlen=HISTORY_TURNS)  # whole turns, so tool pairs never split
        self.feed = deque(maxlen=30)  # recent lines, shown on the phone page
        self.busy = False
        self.muted = False
        self._shushed = False
        self._spoke = False
        self._followup_until = 0.0
        self._woke_at = 0.0
        self._spec = None  # an early start waiting for the VAD to rule
        self._talk_start = 0.0
        self._overheard = deque(maxlen=5)
        self._pool = ThreadPoolExecutor(2)  # transcripts that run alongside the LLM
        self.wake = None
        if config.WAKE == "oww":
            from juno.wake import Wake  # only needs openwakeword when it's switched on
            self.wake = Wake(audio.in_rate, self._on_wake)
        # a hearing LLM answers fast enough that a filler would just talk over it
        self._fillers = [] if config.LLM_HEARS else [openrouter.speak(f) for f in prompts.FILLERS]

    # --- called from other threads ---

    def on_frame(self, frame):
        """Mic thread: every chunk of audio lands here."""
        if self.wake and not self.muted:
            self.wake.feed(frame)  # the detector hears everything, even while Juno thinks
        # muted, or thinking / running tools; but keep listening during an early start, they may not be done
        if self.muted or (self.busy and not self.audio.playing() and not self._spec):
            if self._spec:
                self._spec.resolve(cancelled=True)
                self._spec = None
            self.vad.reset()
            return
        was_talking = self.vad.talking
        clip = self.vad.feed(frame)
        if self.vad.talking and not was_talking:
            self._talk_start = time.monotonic()  # the window is judged by when speech began
        if self._spec:
            return self._follow_spec(clip)
        if self.busy:  # Juno is talking, so anything said now is a barge-in, like the Go agent
            if clip:  # transcribe off-thread so the mic loop never stalls
                threading.Thread(target=self._check_barge, args=(clip,), daemon=True).start()
            return
        if self.vad.talking and not was_talking:
            if time.monotonic() <= self._followup_until:  # only look attentive when Juno is in a conversation
                self.motion.set("listening")
        early = self.vad.take_early()
        if early:
            return self._start_spec(early)
        if clip:
            self.inbox.put(("heard", (clip, self._talk_start)))
        elif was_talking and not self.vad.talking:
            self.motion.set("idle")  # too short, thrown away

    def _start_spec(self, early):
        self._spec = _Spec()
        self.inbox.put(("heard", (early, self._talk_start, self._spec)))

    def _follow_spec(self, clip):
        """Mic thread, after an early start: did they stop, or keep going?"""
        if self.vad.take_resumed():
            self._spec.resolve(cancelled=True)
            log.info("kept talking, dropped the early start")
        early = self.vad.take_early()
        if early:  # paused again: try again with the longer clip
            self._start_spec(early)
        if clip:
            if self._spec.cancelled:  # hit the 15 s cap while talking: answer the whole thing normally
                self.inbox.put(("heard", (clip, self._talk_start)))
            self._spec.resolve(cancelled=False)  # a full second of quiet: the reply was already underway
            self._spec = None

    def _on_wake(self):
        """Detector thread: "hey Juno" was just said."""
        self._woke_at = time.monotonic()
        if self.audio.playing():
            self.shush()  # instant barge-in, no transcript needed
        elif not self.busy:
            self.motion.nod()
            self.motion.set("listening")

    def shush(self):
        """Phone button: stop talking now."""
        self._shushed = True
        self.audio.shush()

    def mute(self, on):
        """Phone toggle: mic off for MC stretches."""
        self.muted = on
        self.feed.append(("mute", "on" if on else "off"))

    def say(self, text):
        self.inbox.put(("say", text))

    def _check_barge(self, clip):
        text = openrouter.transcribe(clip, self.audio.in_rate).strip()
        if not text:
            return
        log.info("barge-in: %s", text)
        self.feed.append(("heard", text))
        self.shush()
        self.inbox.put(("barge", text))  # already transcribed, answered next

    # --- worker thread ---

    def run(self):
        while True:
            kind, data = self.inbox.get()
            self.busy = True
            self._shushed = False
            self._spoke = False
            try:
                if kind == "heard":
                    self._heard(*data)
                elif kind == "barge":
                    self._answer(data, called=True)
                elif kind == "say":
                    self._speak(data)
            except Exception:
                log.exception("%s event failed", kind)
            while self.audio.playing():  # let the last sentence finish before listening again
                time.sleep(0.05)
            if self._spoke:  # set before busy drops, so the next clip lands inside the window
                self._followup_until = time.monotonic() + FOLLOWUP_S
            self.motion.set("idle")
            self.busy = False

    def _heard(self, clip, started, spec=None):
        in_window = started <= self._followup_until
        woke = self._woke_at >= started - 0.3  # the detector fired during this clip
        if config.LLM_HEARS:  # the LLM listens to the clip itself; the transcript only gates and logs
            stt = self._pool.submit(openrouter.transcribe, clip, self.audio.in_rate)
            recent = self._recent_overheard()
            parts = [openrouter.audio_part(clip, self.audio.in_rate),
                     {"type": "text", "text": "(If this clip says Juno, it's for you: answer it.)"}]
            if recent:
                parts.insert(0, {"type": "text", "text": f"(said nearby just before: {recent})"})
            gate = _WakeGate(self, stt, in_window, woke, spec)
            self._respond(parts, gate, recent)
            # follow-ups without "Juno" go to the text model, which is better at passing; so do calls the
            # hearing model wrongly passed on
            if gate.verdict == "window" or (gate.verdict == "called" and gate.passed):
                self._answer(gate.transcript(), called=False)
            return
        text = openrouter.transcribe(clip, self.audio.in_rate).strip()
        log.info("heard: %s", text)
        self.feed.append(("heard", text))
        if not text:
            return
        called = woke or bool(WAKE.search(text))
        if not called and not in_window:
            self._overheard.append((time.monotonic(), text))  # in case the next line is "Juno, do that"
            return
        self._answer(text, called)

    def _answer(self, text, called):
        if called:  # no nod or filler for overheard follow-ups, Juno may pass on them
            self.motion.nod()
            if self._fillers:
                self.audio.play(random.choice(self._fillers))
        self.motion.set("thinking")
        self._respond(self._with_overheard(text))

    def _recent_overheard(self):
        now = time.monotonic()
        return " / ".join(t for when, t in self._overheard if now - when < OVERHEARD_S)

    def _with_overheard(self, text):
        recent = self._recent_overheard()
        self._overheard.clear()
        return f"(said nearby just before: {recent})\n{text}" if recent else text

    def _judge(self, text, in_window):
        """Logs what was heard. "called" if it named Juno, "window" if it came right after Juno spoke, else False."""
        log.info("heard: %s", text)
        self.feed.append(("heard", text))
        if not text:
            return False
        if WAKE.search(text):
            self.motion.nod()
            self.motion.set("thinking")
            return "called"
        if in_window:
            return "window"
        self._overheard.append((time.monotonic(), text))  # in case the next line is "Juno, do that"
        return False

    def _respond(self, content, gate=None, recent=""):
        turn = [{"role": "user", "content": content}]
        for _ in range(MAX_TOOL_ROUNDS):
            messages = [{"role": "system", "content": prompts.system()}]
            messages += [m for t in self.history for m in t] + turn
            said, calls, passed = self._stream_reply(messages, gate)
            if passed:
                if not gate:
                    log.info("passed")
                elif gate.verdict == "called":
                    log.info("hearing model passed on a call, asking the text model")
                    gate.passed = True
                return  # not for Juno: keep it out of history
            self._spoke = self._spoke or bool(said)
            if self._shushed:
                calls = []  # never leave a tool call without its result in history
            # an assistant message can only be empty if it carries tool calls
            msg = {"role": "assistant", "content": said or ("" if calls else "...")}
            if calls:
                msg["tool_calls"] = [{"id": c["id"], "type": "function",
                                      "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                                     for c in calls]
            turn.append(msg)
            if not calls:
                break
            self.motion.set("thinking")
            for c in calls:
                turn.append({"role": "tool", "tool_call_id": c["id"], "content": self._run_tool(c)})
        if gate:  # history keeps the words, not the audio
            self._overheard.clear()
            words = gate.transcript()
            turn[0] = {"role": "user", "content": f"(said nearby just before: {recent})\n{words}" if recent else words}
        self.history.append(turn)

    def _stream_reply(self, messages, gate=None):
        """Speaks the reply sentence by sentence as it streams. Returns (said, tool calls, passed).
        With a gate, nothing is spoken or run until the transcript says the clip was for Juno."""
        said, calls, buf = [], [], ""
        # the hearing model takes clips; text (follow-ups, barge-ins) goes to the text model when there is one
        model = config.LLM_MODEL if gate or not config.LLM_HEARS else config.TEXT_MODEL
        reply = openrouter.chat(messages, tools.SCHEMAS, model)
        try:
            for kind, data in reply:
                if self._shushed:
                    break
                if gate and gate.ready() and not gate.check():
                    return "", [], True  # transcript is back and it wasn't for us: drop the reply
                if kind == "tool_calls":
                    calls = data
                    continue
                buf += data
                *done, buf = SENTENCE_END.split(buf)
                for sentence in done:
                    if not self._say_capped(sentence, said, gate):
                        return "", [], True
        finally:
            reply.close()
        tail = buf.strip()
        if tail and not self._shushed and not self._say_capped(tail, said, gate):
            return "", [], True
        if gate and not gate.check():  # covers replies that were only tool calls, or nothing
            return "", [], True
        return " ".join(said), calls, False

    def _say_capped(self, sentence, said, gate=None):
        """Speaks one sentence unless past the cap. False means don't say anything: Juno passed,
        or the clip wasn't for Juno."""
        if prompts.PASS in sentence.lower():
            return False
        if gate and not gate.check():  # waits for the transcript if it isn't back yet
            return False
        if len(said) < prompts.MAX_SENTENCES:  # past the cap, keep reading only to catch tool calls
            self._speak(sentence)
            said.append(sentence)
        return True

    def _speak(self, text):
        if self._shushed:
            return
        try:
            pcm = openrouter.speak(text)
        except Exception as e:  # one failed TTS call shouldn't sink the whole reply
            log.warning("tts failed, skipping %r: %s", text, e)
            return
        if self._shushed:  # pressed while TTS was in flight
            return
        self.motion.set("speaking")
        self.audio.play(pcm)
        log.info("juno: %s", text)
        self.feed.append(("juno", text))

    def _run_tool(self, call):
        # every tool's errors end up here: the model gets the error as text and can recover
        try:
            args = json.loads(call["args"] or "{}")
            log.info("tool %s(%s)", call["name"], args)
            return tools.TOOLS[call["name"]](**args)
        except Exception as e:
            log.warning("tool %s failed: %s", call["name"], e)
            return json.dumps({"error": f"{type(e).__name__}: {e}"})


class _Spec:
    """A clip sent off at the first short pause. The VAD rules later whether it really was the end."""

    def __init__(self):
        self.decided = threading.Event()
        self.cancelled = False

    def resolve(self, cancelled):
        if not self.decided.is_set():
            self.cancelled = cancelled
            self.decided.set()

    def wait(self):
        self.decided.wait(3.0)  # safety net: never hang the worker
        return self.decided.is_set() and not self.cancelled


class _WakeGate:
    """For a clip the LLM hears directly: did it name Juno? Asks the transcript once, then remembers.
    Only "called" lets the hearing model speak; "window" lines are handed to the text model instead."""

    def __init__(self, agent, stt, in_window, woke=False, spec=None):
        self.agent, self.stt, self.in_window = agent, stt, in_window
        self.spec = spec
        self.verdict = "called" if woke else None  # the local detector already heard "hey Juno"
        self.woke = woke
        self.text = None
        self.passed = False

    def transcript(self):
        """The words, for logs and history. A woken clip never needed them to decide."""
        if self.text is None:
            self.text = self.stt.result().strip()
            if self.woke:
                log.info("heard (woke): %s", self.text)
                self.agent.feed.append(("heard", self.text))
        return self.text

    def ready(self):
        if self.spec and not self.spec.decided.is_set():
            return False  # the VAD hasn't ruled yet
        if self.spec and self.spec.cancelled:
            return True  # dropped: let the stream bail out now
        return self.verdict is not None or self.stt.done()

    def check(self):
        if self.spec and not self.spec.wait():  # blocks until the VAD rules, at most ~0.6 s
            self.verdict = "dropped"  # they kept talking: say nothing, log nothing
            return False
        if self.verdict is None:
            self.verdict = self.agent._judge(self.transcript(), self.in_window)
        return self.verdict == "called"
