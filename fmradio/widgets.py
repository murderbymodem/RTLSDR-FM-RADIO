"""The window's own controls, in the manner of Plasma's."""

from PySide6.QtCore import QByteArray, QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

from . import launcher, plasma

# What Plasma's icon themes call the same things.
_NAMES = {
    "seek-down": "media-skip-backward", "seek-up": "media-skip-forward", "step-down": "go-previous", "step-up": "go-next",
    "volume": "audio-volume-high", "muted": "audio-volume-muted", "record": "media-record", "power": "system-shutdown",
    "settings": "configure",
}


# For desktops without those.
_ICONS = {
    "seek-down": '<path d="M12 5 5 12l7 7M20 5l-7 7 7 7"/>',
    "seek-up": '<path d="m12 5 7 7-7 7M4 5l7 7-7 7"/>',
    "step-down": '<path d="m15 5-7 7 7 7"/>',
    "step-up": '<path d="m9 5 7 7-7 7"/>',
    "volume": '<path d="M4 9v6h4l5 4V5L8 9zM16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11"/>',
    "muted": '<path d="M4 9v6h4l5 4V5L8 9zM16.5 9.5l5 5M21.5 9.5l-5 5"/>',
    "record": '<circle cx="12" cy="12" r="6" fill="currentColor"/>',
    "settings": '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>',
    "power": '<path d="M12 3v8M6.5 6.5a8 8 0 1 0 11 0"/>',
}


def _drawn(svg):
    pixmap = QPixmap(96, 96)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return pixmap


def icon(name, theme):
    """The desktop's icon for something, or our own."""
    result = QIcon()
    native = plasma.icon(_NAMES[name], theme.dark)
    for mode, colour in ((QIcon.Mode.Normal, theme.text), (QIcon.Mode.Disabled, theme.faded)):
        if native:
            svg = plasma.tint(native, colour)
        else:
            shade = theme.warning if name == "record" else colour
            svg = (
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" color="{shade}" stroke="{shade}" '
                f'stroke-width="1.4">{_ICONS[name]}</svg>'
            )
        result.addPixmap(_drawn(svg), mode)
    return result


def mhz(hz):
    return f"{hz / 1e6:.1f}"


def sized_font(widget, size, weight=QFont.Weight.Normal):
    font = QFont(widget.font())
    font.setPixelSize(max(1, round(size)))
    font.setWeight(weight)
    return font


def dress(app, theme):
    """Give the whole program the desktop's colours and font. (KDE's own style can't be bundled, so we imitate it.)"""
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(_drawn(launcher.picture()[0])))
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    if plasma.font():
        font.setFamily(plasma.font())
    app.setFont(font)
    role = QPalette.ColorRole
    palette = QPalette(QColor(theme.button), QColor(theme.window))
    for which, colour in (
        (role.WindowText, theme.text), (role.Text, theme.text), (role.ButtonText, theme.text), (role.Base, theme.view),
        (role.AlternateBase, theme.window), (role.PlaceholderText, theme.quiet), (role.Highlight, theme.accent),
        (role.HighlightedText, theme.on_accent), (role.Link, theme.accent),
    ):
        palette.setColor(which, QColor(colour))
    for which in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, which, QColor(theme.faded))
    app.setPalette(palette)


class _Line:
    """One item of text in NowPlaying."""

    def __init__(self, owner, size, weight, colour, gap):
        self._owner, self._text = owner, ""
        self.size, self.weight, self.colour, self.gap = size, weight, QColor(colour), gap

    def text(self):
        return self._text

    def setText(self, text):
        if text != self._text:
            self._text = text
            self._owner.changed()

    def clear(self):
        self.setText("")


class NowPlaying(QWidget):
    """Station, song and message. Text wraps, and shrinks together until all of it fits."""

    SMALLEST = 0.35

    def __init__(self, theme):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.scale = 1.0
        self.corner = None  # a widget sharing our top right corner
        bold, medium, normal = QFont.Weight.Bold, QFont.Weight.DemiBold, QFont.Weight.Normal
        self.station = _Line(self, 15, medium, theme.quiet, 0)
        self.title = _Line(self, 38, bold, theme.text, 4)
        self.artist = _Line(self, 23, normal, theme.text, 3)
        self.album = _Line(self, 16, normal, theme.quiet, 3)
        self.message = _Line(self, 15, normal, theme.quiet, 6)
        self._lines = (self.station, self.title, self.artist, self.album, self.message)

    def changed(self):
        self.setAccessibleName(". ".join(line.text() for line in self._lines if line.text()))
        self.update()

    def arrange(self):
        """[(line, font, rect)] at the largest size that fits, and whether it does."""
        for self._wrap in (Qt.TextFlag.TextWordWrap, Qt.TextFlag.TextWrapAnywhere):  # split words only if we must
            placed, fits = self._arrange()
            if fits:
                break
        return placed, fits

    def _arrange(self):
        shrink = 1.0
        while True:
            y, placed, fits = 0, [], True
            for line in self._lines:
                if not line.text():
                    continue
                font = QFont(self.font())
                font.setWeight(line.weight)
                font.setPixelSize(max(9, round(line.size * self.scale * shrink)))
                y += line.gap * self.scale * shrink
                width = self.width()
                if self.corner and line is self.station:
                    width -= self.corner.width() + 12 * self.scale
                elif self.corner:
                    y = max(y, self.corner.height())
                room = QRect(0, 0, int(width), 100_000)
                needed = QFontMetrics(font).boundingRect(room, self._wrap, line.text())
                fits = fits and needed.width() <= width
                placed.append((line, font, QRectF(0, y, width, needed.height())))
                y += needed.height()
            fits = fits and y <= self.height()
            if fits or shrink <= self.SMALLEST:
                return placed, fits
            shrink -= 0.05

    def paintEvent(self, _event):
        painter = QPainter(self)
        for line, font, rect in self.arrange()[0]:
            painter.setFont(font)
            painter.setPen(line.colour)
            painter.drawText(rect, self._wrap, line.text())


class Artwork(QWidget):
    """Album cover, or plain black without one."""

    SIZE = 164

    def __init__(self):
        super().__init__()
        self._pixmap = None
        self.set_scale(1.0)

    def set_scale(self, scale):
        self.setFixedSize(round(self.SIZE * scale), round(self.SIZE * scale))

    def show_image(self, data):
        pixmap = QPixmap()
        self._pixmap = pixmap if data and pixmap.loadFromData(data) else None
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self._pixmap:
            painter.drawPixmap(self.rect(), self._pixmap)


class Readout(QWidget):
    """The frequency in large digits. The wheel steps through channels.

    Click it (or focus it) and type: 9 8 1 tunes to 98.1, 1 0 3 5 to 103.5. The last
    digit tunes at once; Enter accepts a whole number early, Escape cancels.
    """

    entered = Signal(int)  # Hz, not yet checked against the band
    stepped = Signal(int)
    CELL, HIGH = 25, 40

    def __init__(self, theme):
        super().__init__()
        self._theme = theme
        self._text = ""
        self._typed = None  # digits so far while editing, else None
        self.setFixedSize(4 * self.CELL + 74, self.HIGH)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setToolTip("Click and type a frequency (F), or scroll to tune")

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text
        self._typed = None
        self.setAccessibleName(f"{text} megahertz")
        self.update()

    def edit(self):
        self.setFocus()
        self._typed = ""
        self.update()

    def _cells(self):
        """Four characters: hundreds, tens, units, tenths."""
        if self._typed is None:
            return self._text.replace(".", "").rjust(4)
        return (self._typed if self._typed.startswith("1") else " " + self._typed).ljust(4)

    def _commit(self):
        cells = self._cells()
        self._typed = None
        self.update()
        if cells[2] != " ":
            self.entered.emit(int(cells[:3]) * 1_000_000 + int(cells[3].strip() or 0) * 100_000)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.edit()

    def focusOutEvent(self, event):
        self._typed = None
        self.update()
        super().focusOutEvent(event)

    def event(self, event):
        # While this has focus, digits belong here rather than to the preset shortcuts.
        if event.type() == QEvent.Type.ShortcutOverride and event.text() and event.text() in "0123456789.,":
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key, text = event.key(), event.text()
        if text and text in "0123456789":
            self._typed = (self._typed or "") + text
            self.update()
            if self._cells()[3] != " ":
                self._commit()
        elif text and text in ".,":
            pass  # the point is fixed on the display
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._commit() if self._typed else self.edit()
        elif key == Qt.Key.Key_Backspace and self._typed:
            self._typed = self._typed[:-1]
            self.update()
        elif key == Qt.Key.Key_Escape:
            self.clearFocus()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        turn = event.angleDelta().y()
        if turn:
            self.stepped.emit(1 if turn > 0 else -1)
        event.accept()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        editing = self._typed is not None
        if self.hasFocus() or editing:
            painter.setPen(QPen(QColor(self._theme.accent), 1.2))
            painter.drawRoundedRect(QRectF(1, 1, 4 * self.CELL + 72, self.HIGH - 2), 3, 3)
        painter.setFont(sized_font(self, 36, QFont.Weight.DemiBold))
        cells = self._cells()
        cursor = max(len(cells.rstrip()), 1) if editing and self._typed else 1 if editing else None
        x, middle = 9, Qt.AlignmentFlag.AlignCenter
        for i, digit in enumerate(cells):
            if i == 3:
                painter.setPen(QColor(self._theme.text))
                painter.drawText(QRectF(x, 0, 12, self.HIGH), middle, ".")
                x += 12
            blank = digit == " "
            painter.setPen(QColor(self._theme.faded if blank else self._theme.accent if i == 3 else self._theme.text))
            painter.drawText(QRectF(x, 0, self.CELL, self.HIGH), middle, "0" if blank else digit)
            if i == cursor:
                painter.fillRect(QRectF(x + 4, self.HIGH - 6, self.CELL - 8, 2.5), QColor(self._theme.warning))
            x += self.CELL
        painter.setFont(sized_font(self, 13))
        painter.setPen(QColor(self._theme.quiet))
        painter.drawText(QRectF(x + 7, 0, 40, self.HIGH - 8), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft, "MHz")


class Status(QLabel):
    """A word that is plain while something is so, and faint while it isn't."""

    def __init__(self, text, theme, colour=None, hide=False):
        super().__init__(text)
        self._colours = theme.faded, colour or theme.text
        self._hide = hide
        self._scale = 1.0
        self.lit = None
        self.set_lit(False)

    def set_scale(self, scale):
        self._scale = scale
        self.setStyleSheet(f"color: {self._colours[self.lit]}; font-size: {round(13 * scale)}px;")

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = bool(lit)
            self.set_scale(self._scale)
            self.setHidden(self._hide and not lit)
            self.setAccessibleName(f"{self.text()} {'on' if lit else 'off'}")


class SignalMeter(QWidget):
    """Rising bars, like the network indicator in Plasma's panel."""

    BARS = 5

    def __init__(self, theme):
        super().__init__()
        self._theme = theme
        self._bars = 0
        self.set_scale(1.0)

    def set_scale(self, scale):
        self._scale = scale
        self.setFixedSize(round((self.BARS * 5 - 2) * scale), round(15 * scale))

    def set_quality(self, db):
        # 6 dB is an empty channel; clean stereo needs the mid twenties.
        bars = min(max(round((db - 7) / 4), 0), self.BARS)
        self.setToolTip(f"Signal: {bars} of {self.BARS}")
        self.setAccessibleName(self.toolTip())
        if bars != self._bars:
            self._bars = bars
            self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.scale(self._scale, self._scale)
        for i in range(self.BARS):
            high = 3 + 3 * i
            painter.fillRect(QRectF(i * 5, 15 - high, 3, high), QColor(self._theme.text if i < self._bars else self._theme.trace))
