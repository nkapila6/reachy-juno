# Robot mic and speaker via the reachy-mini SDK. Adapted from reachy-11labs-agent.
import logging
import os
import threading
import time
import urllib.request

import numpy as np

from juno import config

log = logging.getLogger(__name__)

# mic DSP settings from the 11labs agent: auto gain + noise suppression
DSP_CONFIG = (
    ("PP_AGCMAXGAIN", (10.0,)),
    ("PP_MIN_NS", (0.8,)),
    ("PP_MIN_NN", (0.8,)),
    ("PP_GAMMA_E", (0.5,)),
    ("PP_GAMMA_ETAIL", (0.5,)),
    ("PP_NLATTENONOFF", (0,)),
    ("PP_MGSCALE", (4.0, 1.0, 1.0)),
)

VOLUME_DRIVE = float(os.environ.get("JUNO_VOLUME", "4"))  # tune on the robot; amixer sets the hardware level
ECHO_TAIL_S = 0.3   # stay deaf a moment after playback so the room echo dies down


class Audio:
    def __init__(self):
        self.robot = None
        self.in_rate = 16000
        self.out_rate = 16000
        self._playing_until = 0.0
        self._stop = threading.Event()

    def start(self):
        from reachy_mini import ReachyMini  # heavy import, only when connecting

        _start_daemon(config.ROBOT_HOST)
        self.robot = ReachyMini(automatic_body_yaw=False)
        self.robot.enable_motors()
        self.robot.wake_up()
        media = self.robot.media
        try:
            media.audio.disable_wobbling()  # motion.py drives the head instead
        except Exception as e:
            log.warning("could not disable wobbling: %s", e)
        media.start_recording()
        media.start_playing()
        time.sleep(1)  # let the pipelines settle before touching the DSP
        try:
            media.audio.apply_audio_config(DSP_CONFIG, verify=True, write_settle_seconds=0.1)
        except Exception as e:
            log.warning("mic DSP config failed: %s", e)
        self.in_rate = media.get_input_audio_samplerate()
        self.out_rate = media.get_output_audio_samplerate()

    def listen(self, on_frame):
        """Calls on_frame(mono int16 array) for each mic chunk, on a background thread."""
        threading.Thread(target=self._mic_loop, args=(on_frame,), daemon=True).start()

    def _mic_loop(self, on_frame):
        n = 0
        while not self._stop.is_set():
            try:
                frame = self.robot.media.get_audio_sample()  # waits up to 20ms
            except Exception:
                time.sleep(0.01)
                continue
            if frame is None or frame.size == 0:
                continue
            if frame.ndim > 1:
                frame = frame.mean(axis=1)  # stereo -> mono
            frame = (frame * 32767).clip(-32768, 32767).astype(np.int16)
            n += 1
            if n % 50 == 1:  # mic level every so often, for tuning VAD_THRESHOLD
                log.info("mic rms=%.0f", np.sqrt(np.mean(frame.astype(np.float32) ** 2)))
            on_frame(frame)

    def play(self, pcm: bytes, rate: int = config.TTS_SAMPLE_RATE):
        """Queues mono int16 audio on the speaker and returns right away."""
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if rate != self.out_rate:
            # straight-line resample, fine for speech
            n_out = int(len(x) * self.out_rate / rate)
            x = np.interp(np.arange(n_out) * rate / self.out_rate, np.arange(len(x)), x)
        # soft clip: quiet parts get the full boost, loud peaks round off instead of crackling
        x = (np.tanh(x * VOLUME_DRIVE) / np.tanh(VOLUME_DRIVE)).astype(np.float32)
        self.robot.media.push_audio_sample(x)
        # the SDK queues audio, so track when the queue will run dry
        start = max(time.time(), self._playing_until)
        self._playing_until = start + len(x) / self.out_rate

    def playing(self) -> bool:
        return time.time() < self._playing_until + ECHO_TAIL_S

    def shush(self):
        self.robot.media.audio.clear_player()  # drops everything queued
        self._playing_until = 0.0

    def stop(self):
        self._stop.set()
        if self.robot:
            self.robot.media.stop_recording()
            self.robot.media.stop_playing()


def _start_daemon(host):
    # the daemon has to bring up the hardware backend before ReachyMini connects
    base = f"http://{host}:8000"
    try:
        urllib.request.urlopen(
            urllib.request.Request(f"{base}/api/daemon/start?wake_up=true", method="POST"),
            timeout=5,
        )
    except Exception as e:
        log.warning("daemon start failed: %s (continuing)", e)
    deadline = time.time() + 25
    while time.time() < deadline:
        try:
            body = urllib.request.urlopen(f"{base}/api/daemon/status", timeout=5).read().decode()
            if '"backend_status":null' not in body:
                time.sleep(2)
                return
        except Exception:
            pass
        time.sleep(1)
    log.warning("daemon not up after 25s")
