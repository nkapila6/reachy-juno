# Local "hey Juno" detector: reacts the moment it's said, before any cloud call.
import logging
import queue
import threading
import time
from pathlib import Path

import numpy as np
from openwakeword.model import Model

log = logging.getLogger(__name__)
MODELS = Path(__file__).parent / "models"  # openwakeword's base models ship here too, so nothing downloads at the venue
THRESHOLD, FRAMES = 0.5, 2  # 81% caught, ~2 false alarms an hour; the transcript vetoes those
CHUNK = 1280  # 80 ms at 16 kHz, what openWakeWord eats
COOLDOWN_S = 2.0


class Wake:
    def __init__(self, rate, on_wake):
        self.rate, self.on_wake = rate, on_wake
        self.model = Model(wakeword_models=[str(MODELS / "hey_juno.onnx")], inference_framework="onnx",
                           melspec_model_path=str(MODELS / "melspectrogram.onnx"),
                           embedding_model_path=str(MODELS / "embedding_model.onnx"))
        self.q = queue.Queue(maxsize=50)
        self.last = 0.0
        threading.Thread(target=self._loop, daemon=True).start()

    def feed(self, frame):
        """Mic thread: never blocks; if the detector falls behind, audio is dropped."""
        try:
            self.q.put_nowait(frame)
        except queue.Full:
            pass

    def _loop(self):
        buf, hits = np.zeros(0, np.int16), 0
        while True:
            x = self.q.get()
            if self.rate != 16000:
                x = np.interp(np.arange(0, len(x), self.rate / 16000), np.arange(len(x)), x).astype(np.int16)
            buf = np.concatenate([buf, x])
            while len(buf) >= CHUNK:
                score = self.model.predict(buf[:CHUNK])["hey_juno"]
                buf = buf[CHUNK:]
                hits = hits + 1 if score > THRESHOLD else 0  # two frames in a row, one spike isn't enough
                if hits >= FRAMES and time.monotonic() - self.last > COOLDOWN_S:
                    self.last, hits = time.monotonic(), 0
                    log.info("wake word (%.2f)", score)
                    self.on_wake()
