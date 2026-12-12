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

from juno import config, openrouter, prompts, tools
from juno.vad import Vad

log = logging.getLogger(__name__)

WAKE = re.compile(r"\bjun(o|eau)\b", re.I)  # STT sometimes spells it Juneau
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
FOLLOWUP_S = 10.0  # after Juno speaks, it hears the room without needing its name
OVERHEARD_S = 30.0  # lines without "Juno" this recent get passed along when someone does call it
HISTORY_TURNS = 10
MAX_TOOL_ROUNDS = 6


class Agent:
    def __init__(self, audio, motion):
        self.audio = audio
        self.motion = motion
        self.inbox = queue.Queue()
        self.vad = Vad(audio.in_rate, config.VAD_THRESHOLD, end_s=1.0)  # 0.7 cut people off mid-thought
        self.history = deque(maxlen=HISTORY_TURNS)  # whole turns, so tool pairs never split
        self.feed = deque(maxlen=30)  # recent lines, shown on the phone page
        self.busy = False
        self.muted = False
        self._shushed = False
        self._spoke = False
        self._followup_until = 0.0
        self._talk_start = 0.0
        self._overheard = deque(maxlen=5)
        self._fillers = [openrouter.speak(f) for f in prompts.FILLERS]  # ready to play instantly

    # --- called from other threads ---

    def on_frame(self, frame):
        """Mic thread: every chunk of audio lands here."""
        if self.muted or (self.busy and not self.audio.playing()):
            self.vad.reset()  # muted, or thinking / running tools
            return
        was_talking = self.vad.talking
        clip = self.vad.feed(frame)
        if self.vad.talking and not was_talking:
            self._talk_start = time.monotonic()  # the window is judged by when speech began
        if self.busy:  # Juno is talking, so anything said now is a barge-in, like the Go agent
            if clip:  # transcribe off-thread so the mic loop never stalls
                threading.Thread(target=self._check_barge, args=(clip,), daemon=True).start()
            return
        if self.vad.talking and not was_talking:
            self.motion.set("listening")
        if clip:
            self.inbox.put(("heard", (clip, self._talk_start)))
        elif was_talking and not self.vad.talking:
            self.motion.set("idle")  # too short, thrown away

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

    def _heard(self, clip, started):
        text = openrouter.transcribe(clip, self.audio.in_rate).strip()
        log.info("heard: %s", text)
        self.feed.append(("heard", text))
        if not text:
            return
        called = bool(WAKE.search(text))
        if not called and started > self._followup_until:
            self._overheard.append((time.monotonic(), text))  # in case the next line is "Juno, do that"
            return
        self._answer(text, called)

    def _answer(self, text, called):
        if called:  # no nod or filler for overheard follow-ups, Juno may pass on them
            self.motion.nod()
            self.audio.play(random.choice(self._fillers))
        self.motion.set("thinking")
        self._respond(self._with_overheard(text))

    def _with_overheard(self, text):
        now = time.monotonic()
        recent = [t for when, t in self._overheard if now - when < OVERHEARD_S]
        self._overheard.clear()
        if not recent:
            return text
        return f"(said nearby just before: {' / '.join(recent)})\n{text}"

    def _respond(self, text):
        turn = [{"role": "user", "content": text}]
        for _ in range(MAX_TOOL_ROUNDS):
            messages = [{"role": "system", "content": prompts.system()}]
            messages += [m for t in self.history for m in t] + turn
            said, calls, passed = self._stream_reply(messages)
            if passed:
                log.info("passed on: %s", text)
                return  # overheard, not for Juno: keep it out of history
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
        self.history.append(turn)

    def _stream_reply(self, messages):
        """Speaks the reply sentence by sentence as it streams. Returns (said, tool calls, passed)."""
        said, calls, buf = [], [], ""
        for kind, data in openrouter.chat(messages, tools.SCHEMAS):
            if self._shushed:
                break
            if kind == "tool_calls":
                calls = data
                continue
            buf += data
            *done, buf = SENTENCE_END.split(buf)
            for sentence in done:
                if not self._say_capped(sentence, said):
                    return "", [], True
        tail = buf.strip()
        if tail and not self._shushed and not self._say_capped(tail, said):
            return "", [], True
        return " ".join(said), calls, False

    def _say_capped(self, sentence, said):
        """Speaks one sentence unless past the cap. False means Juno chose to pass."""
        if prompts.PASS in sentence.lower():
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
