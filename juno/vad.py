# Energy-based speech detector: cuts the mic stream into one clip per utterance.
from collections import deque

import numpy as np


class Vad:
    def __init__(self, sample_rate, threshold, start_s=0.15, end_s=0.7,
                 preroll_s=0.3, min_s=0.4, max_s=15.0, early_s=None):
        self.threshold = threshold
        # all timings converted to sample counts
        self.start_n = int(start_s * sample_rate)
        self.end_n = int(end_s * sample_rate)
        self.min_n = int(min_s * sample_rate)
        self.max_n = int(max_s * sample_rate)
        self.preroll_n = int(preroll_s * sample_rate)
        self.early_n = int(early_s * sample_rate) if early_s else None  # a short pause sends the clip off early
        # recent audio kept while idle, so the first syllable isn't cut off
        self.preroll = deque()
        self.preroll_len = 0
        self.reset()

    def reset(self):
        self.talking = False
        self.loud_n = 0   # loud samples in a row, while waiting
        self.quiet_n = 0  # quiet samples in a row, while talking
        self.clip = []
        self.clip_n = 0
        self.sent_early = False  # this pause already sent the clip early
        self.early = None        # waiting for the agent to pick it up
        self.resumed = False     # spoke again after the clip went early

    def feed(self, frame: np.ndarray) -> bytes | None:
        """frame is mono int16. Returns a finished utterance, or None."""
        rms = np.sqrt(np.mean(frame.astype(np.float32) ** 2))
        loud = rms > self.threshold
        n = len(frame)

        if not self.talking:
            self._keep_preroll(frame)
            self.loud_n = self.loud_n + n if loud else 0
            if self.loud_n >= self.start_n:
                # speech started: the clip begins with the pre-roll
                self.talking = True
                self.clip = list(self.preroll)
                self.clip_n = self.preroll_len
                self.preroll.clear()
                self.preroll_len = 0
            return None

        self.clip.append(frame)
        self.clip_n += n
        if loud:
            if self.sent_early:
                self.loud_n += n
                if self.loud_n >= self.start_n:  # really talking again, not a click
                    self.sent_early, self.resumed = False, True
            self.quiet_n = 0
        else:
            self.loud_n = 0
            self.quiet_n += n
            if self.early_n and not self.sent_early and self.quiet_n >= self.early_n and self.clip_n >= self.min_n:
                self.sent_early = True
                self.early = np.concatenate(self.clip).tobytes()
        if self.quiet_n >= self.end_n or self.clip_n >= self.max_n:
            return self._finish()
        return None

    def take_early(self):
        early, self.early = self.early, None
        return early

    def take_resumed(self):
        resumed, self.resumed = self.resumed, False
        return resumed

    def _keep_preroll(self, frame):
        self.preroll.append(frame)
        self.preroll_len += len(frame)
        # drop the oldest frames while we'd still have enough without them
        while self.preroll_len - len(self.preroll[0]) >= self.preroll_n:
            self.preroll_len -= len(self.preroll.popleft())

    def _finish(self):
        clip, clip_n = self.clip, self.clip_n
        self.reset()
        if clip_n < self.min_n:
            return None  # too short: a cough or a bump
        return np.concatenate(clip).tobytes()
