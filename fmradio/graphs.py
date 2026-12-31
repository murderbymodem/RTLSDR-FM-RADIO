"""The graphs: signals around the station, their recent past, and the whole band."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from .config import REGIONS
from .scope import BAND_LOW, BAND_STEP, BINS, WIDTH
from .themes import mix
from .widgets import mhz, sized_font

TOP = 42  # dB above the noise at the top of a graph
CHANNEL = 200_000  # Hz a station occupies


def _fade(accent, top, bottom):
    fill = QLinearGradient(0, top, 0, bottom)
    strong, weak = QColor(accent), QColor(accent)
    strong.setAlpha(120)
    weak.setAlpha(14)
    fill.setColorAt(0, strong)
    fill.setColorAt(1, weak)
    return fill


def _curve(painter, x, y, bottom, accent, top):
    """A line graph with the space under it tinted.

    Drawn many times a second. Qt has a fast way to draw smooth lines one pixel wide, and
    is some 40 times slower at anything thicker, so a heavier line is two thin ones.
    """
    line = QPolygonF([QPointF(a, b) for a, b in zip(x.tolist(), y.tolist())])
    shape = QPainterPath()
    shape.addPolygon(line)
    shape.lineTo(x[-1], bottom)
    shape.lineTo(x[0], bottom)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.fillPath(shape, _fade(accent, top, bottom))
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(accent), 0))
    painter.drawPolyline(line)
    painter.drawPolyline(line.translated(0, 0.5))


class BandView(QWidget):
    """The whole band, as last heard. Click or drag to tune."""

    tuned = Signal(int)
    HEIGHT = 96

    def __init__(self, theme, scope):
        super().__init__()
        self._theme, self._scope = theme, scope
        self.names = {}  # frequency -> station name
        self.region = REGIONS["americas"]
        self.frequency = self.region.low
        self.stations = []
        self.presets = []
        self.set_scale(1.0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Whole band")
        self._timer = QTimer(self, interval=200)
        self._timer.timeout.connect(self.update)

    def showEvent(self, _event):
        self._timer.start()

    def hideEvent(self, _event):
        self._timer.stop()

    def set_scale(self, scale):
        self._scale = scale
        self.setFixedHeight(round(self.HEIGHT * scale))

    def _width(self):
        return self.width() / self._scale

    def _x(self, hz):
        margin = 26
        span = self.region.high - self.region.low
        return margin + (hz - self.region.low) / span * (self._width() - 2 * margin)

    def _hz(self, x):
        margin = 26
        region = self.region
        share = min(max((x - margin) / (self._width() - 2 * margin), 0), 1)
        hz = region.low + round(share * (region.high - region.low) / region.step) * region.step
        # Snap to a known station within a few pixels.
        near = [s for s in self.stations if abs(self._x(s) - x) <= 5]
        return min(near, key=lambda s: abs(self._x(s) - x)) if near else hz

    def _pick(self, event):
        hz = self._hz(event.position().x() / self._scale)
        if hz != self.frequency:
            self.frequency = hz
            self.update()
            self.tuned.emit(hz)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pick(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._pick(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self._scale, self._scale)
        wide, top, base = self._width(), 26, self.HEIGHT - 22
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._theme.view))
        painter.drawRect(QRectF(0, 0, wide, self.HEIGHT))

        here = self._x(self.frequency)
        half = (self._x(self.frequency + CHANNEL // 2) - here)
        glow = QColor(self._theme.accent)
        glow.setAlpha(60)
        painter.fillRect(QRectF(here - half, 6, 2 * half, base - 6), glow)

        painter.setFont(sized_font(self, 12))
        for whole in range(-(-self.region.low // 1_000_000), self.region.high // 1_000_000 + 1):
            x = self._x(whole * 1_000_000)
            painter.setPen(QPen(QColor(self._theme.line), 1))
            painter.drawLine(QPointF(x, base), QPointF(x, base + 4))
            if whole % 2 == 0:
                painter.setPen(QColor(self._theme.quiet))
                painter.drawText(QRectF(x - 20, base + 4, 40, 15), Qt.AlignmentFlag.AlignCenter, str(whole))
        painter.setPen(QPen(QColor(self._theme.line), 1))
        painter.drawLine(QPointF(self._x(self.region.low), base), QPointF(self._x(self.region.high), base))
        self._draw_signals(painter, top, base)

        for hz in self.stations:
            painter.fillRect(QRectF(self._x(hz) - 1.5, base - 1, 3, 4), QColor(self._theme.accent))
        painter.fillRect(QRectF(here - 1, 6, 2, base - 6), QColor(self._theme.accent))
        self._draw_names(painter, here)

    def _draw_signals(self, painter, top, base):
        band = self._scope.band
        first, last = (round((hz - BAND_LOW) / BAND_STEP) for hz in (self.region.low, self.region.high))
        part = band[first:last]
        # The strongest signal for each pixel, or narrow stations would come and go with the size.
        each = max(1, int(len(part) / (self._width() - 52)))
        part = part[: len(part) // each * each].reshape(-1, each).max(axis=1)
        known = ~np.isnan(part)
        x = self._x(self.region.low) + (np.arange(len(part)) + 0.5) * each * BAND_STEP / (
            self.region.high - self.region.low) * (self._width() - 52)
        y = base - np.clip(part / TOP, 0, 1) * (base - top)
        edges = np.flatnonzero(np.diff(np.concatenate(([0], known, [0]))))
        for start, stop in zip(edges[::2], edges[1::2]):
            if stop - start > 1:
                _curve(painter, x[start:stop], y[start:stop], base, self._theme.accent, top)
        if known.mean() < 0.4 and not self.stations:
            painter.setPen(QColor(self._theme.quiet))
            left = 0.3 if self.frequency > (self.region.low + self.region.high) / 2 else 0.7
            painter.drawText(QRectF(self._width() * left - 150, top, 300, base - top - 6), Qt.AlignmentFlag.AlignCenter,
                             "Scan to see the whole band")

    def _draw_names(self, painter, here):
        """Names along the top: the current station first, then whichever others fit."""
        taken = []
        font = sized_font(self, 12, QFont.Weight.DemiBold)
        painter.setFont(font)
        for hz in sorted(self.names, key=lambda hz: (hz != self.frequency, hz not in self.presets, hz)):
            if not self.region.low <= hz <= self.region.high:
                continue
            name = self.names[hz]
            wide = QFontMetricsF(font).horizontalAdvance(name) + 8
            left = min(max(self._x(hz) - wide / 2, 6), self._width() - wide - 6)
            if any(left < b and a < left + wide for a, b in taken):
                continue
            taken.append((left, left + wide))
            current = hz == self.frequency
            if current:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(self._theme.accent))
                painter.drawRoundedRect(QRectF(left, 6, wide, 17), 3, 3)
            painter.setPen(QColor(self._theme.on_accent if current else self._theme.quiet))
            painter.drawText(QRectF(left, 6, wide, 17), Qt.AlignmentFlag.AlignCenter, name)


def _palette(theme):
    """256 waterfall colours, from the panel's background through the accent to a bright (or, on white, dark) peak."""
    hue = QColor(theme.accent)
    if not theme.dark:
        return _blend([(0, QColor(theme.view)), (0.25, QColor(mix(theme.view, theme.accent, 0.25))), (0.65, hue),
                       (1, QColor(mix(theme.accent, "#000000", 0.7)))])
    return _blend([
        (0, QColor(theme.view)), (0.22, QColor.fromHsvF(hue.hsvHueF(), 0.75, 0.22)),
             (0.6, QColor.fromHsvF(hue.hsvHueF(), 0.85, 0.75)), (0.82, hue), (1, QColor("#ffffff")),
    ])


def _blend(stops):
    at = np.linspace(0, 1, 256)
    channels = [np.interp(at, [s for s, _ in stops], [getattr(c, part)() for _, c in stops]) for part in ("red", "green", "blue")]
    red, green, blue = (np.round(c).astype(np.uint32) for c in channels)
    return 0xFF000000 | red << 16 | green << 8 | blue


class ScopeView(QWidget):
    """The signals around the station: strength now, and a waterfall of the last few seconds."""

    tuned = Signal(int)
    ROWS = 240  # about 14 seconds
    AXIS = 18

    def __init__(self, theme, scope):
        super().__init__()
        self._theme, self._scope = theme, scope
        self._scale = 1.0
        self.frequency, self.region = 0, REGIONS["americas"]
        self._centre = None
        self._trace = np.zeros(BINS, np.float32)
        self._pointer = None
        self._colours = _palette(theme)
        self._pixels = np.full((self.ROWS, BINS), self._colours[0], np.uint32)
        self._next = 0  # the row to write; the newest is just after it
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Signals near this station")
        self._timer = QTimer(self, interval=40)
        self._timer.timeout.connect(self.advance)

    def set_scale(self, scale):
        self._scale = scale
        self.update()

    def showEvent(self, _event):
        self._timer.start()

    def hideEvent(self, _event):
        self._timer.stop()

    def advance(self):
        rows, live = self._scope.take_rows(), self._scope.live
        if not rows:
            return
        for centre, strength in rows:
            self._move_to(centre)
            shade = np.clip(strength / TOP * 255, 0, 255).astype(np.uint8)
            self._next = (self._next - 1) % self.ROWS
            self._pixels[self._next] = self._colours[shade]
        if live and live[0] == self._centre:
            self._trace += (live[1] - self._trace) * 0.35
        self.update()

    def _move_to(self, centre):
        """After tuning, slide what is already drawn so that it still lines up with the scale."""
        if centre == self._centre:
            return
        shift = BINS if self._centre is None else round((centre - self._centre) / WIDTH * BINS)
        self._centre = centre
        for data, blank in ((self._pixels, self._colours[0]), (self._trace[None], 0)):
            if abs(shift) >= BINS:
                data[:] = blank
            elif shift:
                data[:] = np.roll(data, -shift, axis=1)
                data[:, slice(-shift, None) if shift > 0 else slice(0, -shift)] = blank

    def _x(self, hz):
        return ((hz - self._centre) / WIDTH + 0.5) * self.width() / self._scale

    def _channel(self, x):
        """The channel under a point, or None."""
        if self._centre is None:
            return None
        hz = self._centre + (x / self.width() - 0.5) * WIDTH
        hz = self.region.low + round((hz - self.region.low) / self.region.step) * self.region.step
        return hz if self.region.low <= hz <= self.region.high else None

    def mousePressEvent(self, event):
        hz = self._channel(event.position().x())
        if event.button() == Qt.MouseButton.LeftButton and hz and hz != self.frequency:
            self.tuned.emit(hz)

    def mouseMoveEvent(self, event):
        self._pointer = self._channel(event.position().x())
        self.update()

    def leaveEvent(self, _event):
        self._pointer = None
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(self._theme.view))
        if self._centre is None:
            return
        painter.scale(self._scale, self._scale)
        wide, high = self.width() / self._scale, self.height() / self._scale
        base = round((high - self.AXIS) * 0.5)
        below = base + self.AXIS

        for hz, alpha in ((self._pointer, 22), (self.frequency, 46)):
            if hz:
                shade = QColor(self._theme.accent if alpha > 30 else self._theme.text)
                shade.setAlpha(alpha)
                left, right = self._x(hz - CHANNEL // 2), self._x(hz + CHANNEL // 2)
                painter.fillRect(QRectF(left, 0, right - left, base), shade)
        painter.setPen(QPen(QColor(self._theme.trace), 1))
        for level in (0.25, 0.5, 0.75):
            painter.drawLine(QPointF(0, base * level), QPointF(wide, base * level))
        y = base - 2 - np.clip(self._trace / TOP, 0, 1) * (base - 10)
        _curve(painter, np.linspace(0, wide, BINS), y, base, self._theme.accent, 0)

        painter.setFont(sized_font(self, 12))
        for step in range(int((self._centre - WIDTH / 2) // 100_000) + 1, int((self._centre + WIDTH / 2) // 100_000) + 1):
            x = self._x(step * 100_000)
            current = step * 100_000 == self.frequency
            if (step * 100_000 - self.region.low) % CHANNEL == 0 or current:
                painter.setPen(QColor(self._theme.text if current else self._theme.quiet))
                painter.drawText(QRectF(x - 25, base, 50, self.AXIS), Qt.AlignmentFlag.AlignCenter, mhz(step * 100_000))

        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        picture = QImage(self._pixels.data, BINS, self.ROWS, BINS * 4, QImage.Format.Format_RGB32)
        first = self.ROWS - self._next  # rows from the newest to the end of the buffer
        room = high - below
        split = below + room * first / self.ROWS
        painter.drawImage(QRectF(0, below, wide, split - below), picture, QRectF(0, self._next, BINS, first))
        if self._next:
            painter.drawImage(QRectF(0, split, wide, high - split), picture, QRectF(0, 0, BINS, self._next))
