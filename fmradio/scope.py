"""What the dongle hears around the station, and across the whole band, as signal strengths."""

import threading
from collections import deque

import numpy as np

from .dsp import IQ_RATE, to_complex

SIZE = 2048  # samples in each transform
BINS = 900  # points across the live view
WIDTH = BINS * 2 * IQ_RATE / SIZE  # Hz; the last few percent at each side is only filter slope
BAND_LOW, BAND_HIGH, BAND_STEP = 87_000_000, 108_500_000, 10_000
_TAPER = np.hanning(SIZE).astype(np.float32)


def strengths(raw):
    """BINS strengths across WIDTH, in dB above the noise."""
    iq = to_complex(raw[: len(raw) // (2 * SIZE) * 2 * SIZE]).reshape(-1, SIZE)
    power = np.fft.fftshift((np.abs(np.fft.fft(iq * _TAPER, axis=1)) ** 2).mean(axis=0))
    middle = SIZE // 2
    power[middle - 3 : middle + 4] = (power[middle - 4] + power[middle + 4]) / 2  # the dongle's own spur
    decibels = 10 * np.log10(power[middle - BINS : middle + BINS].reshape(BINS, 2).mean(axis=1) + 1e-9)
    return (decibels - np.percentile(decibels, 15)).astype(np.float32)


class Scope:
    """Filled by the radio's thread, read by the window's."""

    def __init__(self):
        self.wanted = False  # measuring costs a little, so only do it for a look that shows it
        self._lock = threading.Lock()
        self._rows = deque(maxlen=60)
        self._half = None
        self.live = None  # (centre in Hz, strengths)
        self.band = np.full((BAND_HIGH - BAND_LOW) // BAND_STEP, np.nan, np.float32)

    def observe(self, centre, raw):
        """Samples from the station being played."""
        if not self.wanted or len(raw) < 2 * SIZE:
            return
        now = strengths(raw)
        with self._lock:
            self.live = centre, now
            if self._half and self._half[0] == centre:  # each waterfall line averages two
                self._rows.append((centre, (self._half[1] + now) / 2))
                self._half = None
            else:
                self._half = centre, now
        self._remember(centre, now, 0.15)

    def survey(self, centre, raw):
        """Samples from a stop on a scan."""
        if self.wanted and len(raw) >= 2 * SIZE:
            self._remember(centre, strengths(raw), 1.0)

    def _remember(self, centre, now, weight):
        hz = centre + (np.arange(BINS) + 0.5) / BINS * WIDTH - WIDTH / 2
        start = int(np.ceil((hz[0] - BAND_LOW) / BAND_STEP))
        stop = int((hz[-1] - BAND_LOW) / BAND_STEP)
        start, stop = max(start, 0), min(stop, len(self.band))
        new = np.interp(BAND_LOW + (np.arange(start, stop) + 0.5) * BAND_STEP, hz, now)
        old = self.band[start:stop]
        self.band[start:stop] = np.where(np.isnan(old), new, old + (new - old) * weight)

    def take_rows(self):
        """Waterfall lines since the last call, oldest first."""
        with self._lock:
            rows = list(self._rows)
            self._rows.clear()
        return rows
