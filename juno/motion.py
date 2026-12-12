# Head and antenna motion for Juno. The sway model is ported from reachy-11labs-agent,
# with poses added for listening, thinking and speaking.
import json
import logging
import math
import random
import threading
import time

from websockets.sync.client import connect

from juno import config

log = logging.getLogger(__name__)

D2R = math.pi / 180

# sway model constants, unchanged from the 11labs agent
BREATHE_Z, BREATHE_HZ = 0.005, 0.1
ANT_SWAY, ANT_HZ = 15 * D2R, 0.5
ANT_REST_R, ANT_REST_L = -0.1745, 0.1745
BODY_YAW, BODY_YAW_HZ = 2.5 * D2R, 0.06
ANT_STIFF, ANT_DAMP = 280.0, 13.0
# (amplitude, Hz) per axis; odd frequencies so it never looks in sync
SWAY = {
    "pitch": (4.5 * D2R, 2.2), "yaw": (7.5 * D2R, 0.6), "roll": (2.25 * D2R, 1.3),
    "x": (0.0045, 0.35), "y": (0.00375, 0.45), "z": (0.00225, 0.25),
}

# per state: how animated (0-1), then head and antenna offsets in degrees
STATES = {
    "idle":      {"level": 0.15, "pitch": 0,  "yaw": 0,  "roll": 0, "ant": 0},
    "listening": {"level": 0.0,  "pitch": 5,  "yaw": 0,  "roll": 8, "ant": 15},
    "thinking":  {"level": 0.1,  "pitch": -8, "yaw": 12, "roll": 0, "ant": -10},
    "speaking":  {"level": 0.7,  "pitch": 0,  "yaw": 0,  "roll": 0, "ant": 0},
}
POSE_TAU = 0.25  # seconds to ease between states
NOD_S, NOD_DEG = 0.4, 10


class Motion:
    def __init__(self):
        self._state = "idle"
        self._nod_at = 0.0
        self._stop = threading.Event()
        self._ws = None
        self._t0 = self._last = time.time()
        self._env = self._loud = 0.0
        self._phase = {k: random.random() * 2 * math.pi for k in SWAY}
        self._off = {"pitch": 0.0, "yaw": 0.0, "roll": 0.0, "ant": 0.0}  # eased offsets, radians
        self._ant = [[ANT_REST_R, 0.0], [ANT_REST_L, 0.0]]  # [position, velocity] per antenna

    def start(self):
        self._ws = connect(f"ws://{config.ROBOT_HOST}:8000/ws/sdk")
        threading.Thread(target=self._drain, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()

    def set(self, state):
        self._state = state  # a key of STATES

    def nod(self):
        self._nod_at = time.time()

    def stop(self):
        self._stop.set()
        try:
            self._ws.send(json.dumps({"type": "goto_sleep"}))
            time.sleep(1.5)
            self._ws.close()
        except Exception as e:
            log.warning("motion stop failed: %s", e)

    def _loop(self):
        while not self._stop.is_set():
            t0 = time.perf_counter()
            try:
                self._ws.send(json.dumps(self._tick()))
            except Exception as e:
                log.warning("motion tick failed: %s", e)
            time.sleep(max(0.0, 0.02 - (time.perf_counter() - t0)))  # 50 Hz

    def _drain(self):
        # the robot replies to commands; read and drop them so the socket buffer doesn't fill
        while not self._stop.is_set():
            try:
                self._ws.recv()
            except Exception:
                break

    def _tick(self):
        now = time.time()
        dt = min(now - self._last, 0.05)
        self._last = now
        t = now - self._t0
        s = STATES[self._state]

        # ease the offsets toward the current state's pose
        k = 1 - math.exp(-dt / POSE_TAU)
        for key in self._off:
            self._off[key] += (s[key] * D2R - self._off[key]) * k

        # 11labs envelope: rises fast when animated, fades slowly
        lv = s["level"]
        target = 1.0 if lv > 0.05 else 0.0
        tau = 0.05 if target > self._env else 0.28
        self._env += (target - self._env) * (1 - math.exp(-dt / tau))
        self._loud += (lv - self._loud) * (1 - math.exp(-dt / 0.06))
        g = min(self._loud ** 0.7 * 2.3, 1.25) * self._env  # overall sway gain

        def osc(axis):
            amp, hz = SWAY[axis]
            return amp * g * math.sin(2 * math.pi * hz * t + self._phase[axis])

        since = now - self._nod_at
        nod = NOD_DEG * D2R * math.sin(math.pi * since / NOD_S) if since < NOD_S else 0.0

        pitch = self._off["pitch"] + osc("pitch") + nod
        yaw = self._off["yaw"] + osc("yaw")
        roll = self._off["roll"] + osc("roll")
        z = BREATHE_Z * math.sin(2 * math.pi * BREATHE_HZ * t) + osc("z")

        # antennas sway in opposition, perk with energy, and spring toward their target
        sway = ANT_SWAY * math.sin(2 * math.pi * ANT_HZ * t) * (0.3 + 0.7 * self._env)
        perk = 5 * D2R * g
        ant = self._off["ant"]
        goals = (ANT_REST_R - sway - perk - ant, ANT_REST_L + sway - perk + ant)
        for a, goal in zip(self._ant, goals):
            a[1] += ((goal - a[0]) * ANT_STIFF - a[1] * ANT_DAMP) * dt
            a[0] += a[1] * dt

        body = BODY_YAW * math.sin(2 * math.pi * BODY_YAW_HZ * t) * (1 - 0.5 * self._env)
        return {
            "type": "set_full_target",
            "head": _se3(osc("x"), osc("y"), z, roll, pitch, yaw),
            "antennas": [self._ant[0][0], self._ant[1][0]],
            "body_yaw": body,
        }


def _se3(x, y, z, roll, pitch, yaw):
    # 4x4 pose matrix (rotation + position), flattened row by row for the robot API
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    return [
        cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr, x,
        sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr, y,
        -sp, cp * sr, cp * cr, z,
        0, 0, 0, 1,
    ]
