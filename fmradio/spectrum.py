"""A spectrum analyser in the style of a hi-fi's: bars of lit segments with falling peaks."""

import time

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .audio import RATE

WINDOW = 4096  # samples analysed at a time
BANDS = 32
LOW, HIGH = 45, 15_000  # Hz; FM carries nothing higher
FLOOR, RANGE = -54, 36  # dB: where bars begin, and the height of a full one
TILT = 3.5  # dB per octave: music weakens with pitch, so lift the treble to match

_EDGES = np.geomspace(LOW, HIGH, BANDS + 1) * WINDOW / RATE
_TAPER = np.hanning(WINDOW).astype(np.float32)
_LIFT = TILT * np.log2(np.sqrt(_EDGES[1:] * _EDGES[:-1]) * RATE / WINDOW / 1000)


def levels(samples):
    """How high each band's bar should be, 0 to 1, for (WINDOW, 2) samples."""
    power = np.abs(np.fft.rfft(samples.mean(axis=1) * _TAPER) / (WINDOW / 4)) ** 2
    bands = [power[int(lo) : max(int(hi), int(lo) + 1)].max() for lo, hi in zip(_EDGES, _EDGES[1:])]
    decibels = 10 * np.log10(np.array(bands) + 1e-12) + _LIFT
    return np.clip((decibels - FLOOR) / RANGE, 0, 1)


class Spectrum(QWidget):
    ROWS = 16
    # Sound is still queued for the speakers when it reaches the history. Show what is audible now.
    DELAY = 0.15
    FALL = 1.6  # bar heights per second
    PEAK_HOLD, PEAK_FALL = 0.5, 0.5

    def __init__(self, history, background, unlit, lit, hot):
        """`history()` gives the History to show, or None for silence."""
        super().__init__()
        self._history = history
        self._colours = [QColor(c) for c in (background, unlit, lit, hot)]
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        # It moves constantly, so spare everything behind it from being redrawn too.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.bars = np.zeros(BANDS)
        self.peaks = np.zeros(BANDS)
        self._held = np.zeros(BANDS)  # when each peak was reached
        self._at = time.monotonic()
        self._pictures = None
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self.advance)
        self.set_scale(1.0)

    def set_scale(self, scale):
        self.setFixedHeight(round(78 * scale))

    def showEvent(self, _event):
        self._timer.start()

    def hideEvent(self, _event):
        self._timer.stop()

    def advance(self):
        now = time.monotonic()
        passed, self._at = min(now - self._at, 0.2), now
        history = self._history()
        samples = history.before(round(self.DELAY * RATE), WINDOW) if history else None
        target = np.zeros(BANDS) if samples is None else levels(samples)
        if not target.any() and not self.peaks.any():
            return  # at rest
        self.bars = np.maximum(target, self.bars - self.FALL * passed).clip(0)
        higher = self.bars >= self.peaks
        self._held[higher] = now
        falling = now - self._held > self.PEAK_HOLD
        self.peaks = np.where(higher, self.bars, (self.peaks - falling * self.PEAK_FALL * passed).clip(0))
        self.update()

    def resizeEvent(self, _event):
        self._pictures = None

    def _segments(self, lit):
        """All the segments, either lit or not. Bars are strips cut from these."""
        ratio = self.devicePixelRatioF()
        background, unlit, colour, hot = self._colours
        picture = QPixmap(self.size() * ratio)
        picture.fill(background)
        painter = QPainter(picture)
        wide, high = picture.width() / BANDS, picture.height() / self.ROWS
        for row in range(self.ROWS):
            shade = unlit if not lit else hot if row < 3 else colour
            for band in range(BANDS):
                # Whole pixels, so every segment is equally sharp.
                size = max(1, round(wide * 0.76)), max(1, round(high * 0.66))
                painter.fillRect(round(band * wide), round(row * high), *size, shade)
        painter.end()
        picture.setDevicePixelRatio(ratio)
        return picture

    def paintEvent(self, _event):
        if self._pictures is None or self._pictures[0].devicePixelRatio() != self.devicePixelRatioF():
            self._pictures = self._segments(False), self._segments(True)
        unlit, lit = self._pictures
        painter = QPainter(self)
        painter.drawPixmap(0, 0, unlit)
        ratio = lit.devicePixelRatio()
        wide, high = lit.width() / BANDS, lit.height() / self.ROWS

        def light(band, top, rows):
            x, y = round(band * wide), round(top * high)
            source = QRectF(x, y, round((band + 1) * wide) - x, round((top + rows) * high) - y)
            area = QRectF(x / ratio, y / ratio, source.width() / ratio, source.height() / ratio)
            painter.drawPixmap(area, lit, source)

        for band in range(BANDS):
            rows = round(self.bars[band] * self.ROWS)
            if rows:
                light(band, self.ROWS - rows, rows)
            peak = round(self.peaks[band] * self.ROWS)
            if peak > rows:
                light(band, self.ROWS - peak, 1)
