# Robot test tools for tuning on the night, without the full agent.
#   juno-mic           mic level + what Juno would hear, flags the wake word
#   juno-say "text"    speak through the robot at the current JUNO_VOLUME
import logging
import queue
import sys
import time

from juno import audio as audio_mod, config, openrouter
from juno.agent import WAKE
from juno.audio import Audio
from juno.vad import Vad


def _logging():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def mic():
    _logging()
    audio = Audio()
    audio.start()
    vad = Vad(audio.in_rate, config.VAD_THRESHOLD)
    clips = queue.Queue()

    def on_frame(frame):
        was_talking = vad.talking
        clip = vad.feed(frame)
        if vad.talking and not was_talking:
            print("  [talking]", flush=True)
        if clip:
            clips.put(clip)

    audio.listen(on_frame)  # audio.py already logs "mic rms" about once a second
    print(f"listening, VAD threshold {config.VAD_THRESHOLD}. Ctrl+C to stop.", flush=True)
    try:
        while True:
            clip = clips.get()  # transcribe here, not on the mic thread
            secs = len(clip) / 2 / audio.in_rate
            text = openrouter.transcribe(clip, audio.in_rate)
            flag = "WAKE" if WAKE.search(text) else "    "
            print(f"{flag} {secs:4.1f}s  {text}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        audio.stop()


def say():
    _logging()
    text = " ".join(sys.argv[1:]) or "Hi, I'm Juno. Can everyone at the back hear me?"
    audio = Audio()
    audio.start()
    try:
        logging.info("volume %.1f: %s", audio_mod.VOLUME_DRIVE, text)
        audio.play(openrouter.speak(text))
        while audio.playing():
            time.sleep(0.05)
    finally:
        audio.stop()
