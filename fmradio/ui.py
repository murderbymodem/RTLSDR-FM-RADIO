"""The window, styled as an imaginary pocket radio from the 1980s' future.

Everything is drawn in code: brushed-metal body, smoked-glass display, capsule keys.
"""

import random
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QPointF, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, QStandardPaths, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap, QPolygonF, QShortcut,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget,
)

from . import __version__, places, shazam, songs
from .audio import RATE as AUDIO_RATE
from .config import REGIONS
from . import launcher
from .launcher import ICON
from .record import PARTIAL, Recorder, write_mp3
from .rds import PTY_RBDS, PTY_RDS, RdsInfo, call_sign, call_sign_is_certain
from .spectrum import Spectrum

METAL = "#c9cbcd"
ENGRAVED = "#2b2e33"  # lettering on metal
GLASS = "#0a1114"
LIT = "#86f5e1"  # display segments
DIM = "#6fb3a8"
UNLIT = "#152528"
HOT = "#ff4f7b"  # needle and active lamps

STYLE = f"""
QWidget {{ color: {ENGRAVED}; font-size: 14px; }}
QDialog {{ background: {METAL}; }}
QToolTip {{ background: {GLASS}; color: {LIT}; border: 1px solid {DIM}; padding: 4px; }}
#display QLabel#unit {{ color: {DIM}; }}
QPushButton, QToolButton {{
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.45 #dfe2e5, stop:0.5 #cdd1d5, stop:1 #e9ebec);
  border: 1px solid #6d7278; border-radius: 20px; font-weight: 600;
  min-height: 40px; max-height: 40px; padding: 0 18px;
}}
QToolButton {{ min-width: 40px; max-width: 40px; padding: 0; }}
QPushButton:hover, QToolButton:hover {{
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.45 #eff1f2, stop:0.5 #dfe2e5, stop:1 #f7f8f8);
}}
QPushButton:pressed, QToolButton:pressed {{
  background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #a9aeb3, stop:1 #c9cdd1);
}}
QPushButton:checked, QToolButton:checked {{
  background: {GLASS}; border: 2px solid {LIT}; color: {LIT}; min-height: 38px; max-height: 38px;
}}
QToolButton:checked {{ border-color: {HOT}; min-width: 38px; max-width: 38px; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid #0e8f7f; min-height: 38px; max-height: 38px; }}
QToolButton:focus {{ min-width: 38px; max-width: 38px; }}
QPushButton:disabled, QToolButton:disabled {{ color: #6f7378; background: #bfc3c7; }}
#titlebar QToolButton {{ border-radius: 13px; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; }}
#titlebar #close:hover {{ background: {HOT}; border-color: #a52d4c; }}
#titlebar #close:pressed {{ background: #d13a61; }}
#settings {{ background: transparent; }}
#display QPushButton {{ background: {UNLIT}; color: {LIT}; border: 1px solid {DIM}; }}
#track {{ background: {GLASS}; border: 1px solid #54585e; border-radius: 27px; }}
QLineEdit {{ background: {GLASS}; color: {LIT}; border: 1px solid #54585e; border-radius: 9px; padding: 6px 10px; }}
QLineEdit:focus {{ border-color: {LIT}; }}
QSlider {{ min-height: 26px; }}
QSlider::groove:horizontal {{ height: 6px; background: #3b474b; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {LIT}; border-radius: 3px; }}
QSlider::handle:horizontal {{
  width: 20px; height: 20px; margin: -8px 0; border: 1px solid #54585e; border-radius: 10px;
  background: qradialgradient(cx:0.4, cy:0.3, radius:0.8, fx:0.4, fy:0.3, stop:0 #ffffff, stop:1 #aeb3b8);
}}
QSlider::handle:horizontal:focus {{ border-color: {HOT}; }}
"""

def style_at(scale):
    """The stylesheet with every length scaled. Radii round down: Qt ignores ones that are too big."""

    def resize(match):
        size = int(match[2]) * scale
        return f"{match[1]}{int(size)}px" if match[1] else f"{max(1, round(size))}px"

    return re.sub(r"(border-radius: )?(\d+)px", resize, STYLE)


_ICONS = {
    "seek-down": '<path d="M12 5 5 12l7 7M20 5l-7 7 7 7"/>',
    "seek-up": '<path d="m12 5 7 7-7 7M4 5l7 7-7 7"/>',
    "step-down": '<path d="m15 5-7 7 7 7"/>',
    "step-up": '<path d="m9 5 7 7-7 7"/>',
    "volume": '<path d="M4 9v6h4l5 4V5L8 9zM16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11"/>',
    "muted": '<path d="M4 9v6h4l5 4V5L8 9zM16.5 9.5l5 5M21.5 9.5l-5 5"/>',
    "record": f'<circle cx="12" cy="12" r="6" fill="{HOT}" stroke="{HOT}"/>',
    "minimise": '<path d="M5 17h14"/>',
    "maximise": '<rect x="5" y="5" width="14" height="14" rx="3"/>',
    "restore": '<path d="M9 9V7a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2h-2"/><rect x="5" y="9" width="10" height="10" rx="2"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "power": '<path d="M12 3v8M6.5 6.5a8 8 0 1 0 11 0"/>',
}


def icon(name):
    result = QIcon()
    for mode, colour in ((QIcon.Mode.Normal, ENGRAVED), (QIcon.Mode.Disabled, "#8b8f94")):
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" '
            f'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">{_ICONS[name]}</svg>'
        )
        pixmap = QPixmap(96, 96)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(QByteArray(svg.encode())).render(painter)
        painter.end()
        result.addPixmap(pixmap, mode)
    return result


def mhz(hz):
    return f"{hz / 1e6:.1f}"


class _Grip(QWidget):
    """An invisible strip along an edge or corner of the window, for resizing it."""

    def __init__(self, body, edges, cursor):
        super().__init__(body)
        self.edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemResize(self.edges)


class Body(QWidget):
    """Brushed-metal case with a screw in each corner. It is the whole window, frame included:
    drag it by any bare part, resize it at the edges, double-click the title bar to maximise."""

    RADIUS = 16
    GRIP = 7

    def __init__(self):
        super().__init__()
        self._pressed = None
        edge, shape = Qt.Edge, Qt.CursorShape
        self._grips = [
            _Grip(self, *grip) for grip in (
                (edge.TopEdge, shape.SizeVerCursor), (edge.BottomEdge, shape.SizeVerCursor),
                (edge.LeftEdge, shape.SizeHorCursor), (edge.RightEdge, shape.SizeHorCursor),
                (edge.TopEdge | edge.LeftEdge, shape.SizeFDiagCursor),
                (edge.BottomEdge | edge.RightEdge, shape.SizeFDiagCursor),
                (edge.TopEdge | edge.RightEdge, shape.SizeBDiagCursor),
                (edge.BottomEdge | edge.LeftEdge, shape.SizeBDiagCursor),
            )
        ]

    def setLayout(self, layout):
        super().setLayout(layout)
        for grip in self._grips:
            grip.raise_()

    def refit(self):
        """A maximised window has square corners and nothing to resize."""
        for grip in self._grips:
            grip.setVisible(not self.window().isMaximized())
        self.update()

    def resizeEvent(self, _event):
        g, c = self.GRIP, 2 * self.GRIP
        w, h = self.width(), self.height()
        places = (
            (c, 0, w - 2 * c, g), (c, h - g, w - 2 * c, g), (0, c, g, h - 2 * c), (w - g, c, g, h - 2 * c),
            (0, 0, c, c), (w - c, h - c, c, c), (w - c, 0, c, c), (0, h - c, c, c),
        )
        for grip, place in zip(self._grips, places):
            grip.setGeometry(*place)

    def mousePressEvent(self, event):
        self._pressed = event.position() if event.button() == Qt.MouseButton.LeftButton else None

    def mouseMoveEvent(self, event):
        # Wait for real movement, so that clicks and double-clicks still work.
        if self._pressed is None:
            return
        if (event.position() - self._pressed).manhattanLength() >= QApplication.startDragDistance():
            self._pressed = None
            self.window().windowHandle().startSystemMove()

    def mouseReleaseEvent(self, _event):
        self._pressed = None

    def mouseDoubleClickEvent(self, event):
        self._pressed = None
        bar = self.findChild(TitleBar)
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= bar.geometry().bottom():
            bar.toggle_maximised()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outline = QPainterPath()
        if self.window().isMaximized():
            outline.addRect(QRectF(self.rect()))
        else:
            outline.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)
        light = QLinearGradient(0, 0, self.width(), self.height())
        for at, colour in ((0, "#dfe1e2"), (0.35, "#c3c6c9"), (0.6, "#d6d8da"), (1, "#acb0b4")):
            light.setColorAt(at, QColor(colour))
        painter.fillPath(outline, light)
        painter.setClipPath(outline)
        grain = random.Random(7)
        for y in range(0, self.height(), 2):
            shade = grain.choice((0, 255))
            painter.setPen(QColor(shade, shade, shade, grain.randrange(4, 22)))
            painter.drawLine(0, y, self.width(), y)
        painter.setClipping(False)
        if not self.window().isMaximized():
            painter.setPen(QPen(QColor("#54585e"), 1))
            painter.drawPath(outline)
        for x in (15, self.width() - 15):
            for y in (15, self.height() - 15):
                painter.setPen(QPen(QColor("#6d7176"), 1))
                painter.setBrush(QColor("#b1b4b8"))
                painter.drawEllipse(QPointF(x, y), 5, 5)
                painter.setPen(QPen(QColor("#54585e"), 1.5))
                painter.drawLine(QPointF(x - 3, y - 2), QPointF(x + 3, y + 2))


class _Engraving(QWidget):
    """The window's title, cut into the metal. Fades while another window is in use."""

    def __init__(self):
        super().__init__()
        self.scale = 1.0

    def paintEvent(self, _event):
        painter = QPainter(self)
        font = QFont(self.font())
        font.setPixelSize(round(13 * self.scale))
        font.setWeight(QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2 * self.scale)
        painter.setFont(font)
        words = self.window().windowTitle().upper()
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.setPen(QColor(255, 255, 255, 170))
        painter.drawText(self.rect().translated(0, max(1, round(self.scale))), align, words)
        painter.setPen(QColor(ENGRAVED if self.window().isActiveWindow() else "#6d7278"))
        painter.drawText(self.rect(), align, words)


class TitleBar(QWidget):
    def __init__(self, dialog=False):
        super().__init__()
        self.setObjectName("titlebar")
        self._badge = QLabel()
        self._words = _Engraving()
        self._words.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.minimise = self._key("minimise", "Minimise", lambda: self.window().showMinimized())
        self.maximise = self._key("maximise", "Maximise", self.toggle_maximised)
        self.close_key = self._key("close", "Close", lambda: self.window().close())
        self.close_key.setObjectName("close")
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.addWidget(self._badge)
        self._row.addWidget(self._words, 1)
        for key in (self.minimise, self.maximise, self.close_key):
            self._row.addWidget(key)
        self.minimise.setHidden(dialog)
        self.maximise.setHidden(dialog)
        self._resizable = not dialog

    def _key(self, name, tip, action):
        key = QToolButton()
        key.setIcon(icon(name))
        key.setToolTip(tip)
        key.setAccessibleName(tip)
        key.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the desktop's own window shortcuts cover these
        key.clicked.connect(action)
        return key

    def set_scale(self, scale):
        self._words.scale = scale
        self.setFixedHeight(round(30 * scale))
        self._row.setSpacing(round(8 * scale))
        size = round(22 * scale)
        self._badge.setPixmap(QIcon(str(ICON)).pixmap(QSize(size, size), self.devicePixelRatioF()))
        for key in (self.minimise, self.maximise, self.close_key):
            key.setIconSize(QSize(round(14 * scale), round(14 * scale)))

    def toggle_maximised(self):
        if self._resizable:
            window = self.window()
            window.showNormal() if window.isMaximized() else window.showMaximized()

    def refit(self):
        big = self.window().isMaximized()
        self.maximise.setIcon(icon("restore" if big else "maximise"))
        self.maximise.setToolTip("Restore" if big else "Maximise")
        self.maximise.setAccessibleName("Restore" if big else "Maximise")
        self._words.update()


class OwnFrame:
    """Mixed into a window to replace the desktop's frame with a Body and TitleBar."""

    def take_over_frame(self, body, titlebar):
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # for the rounded corners
        self._frame = (body, titlebar)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.WindowStateChange, QEvent.Type.ActivationChange):
            self._refit()

    def showEvent(self, event):
        super().showEvent(event)
        self._refit()

    def _refit(self):
        for part in getattr(self, "_frame", ()):
            part.refit()


def dress(app):
    """Fix the app's basic look, so the desktop's own style and colours (a dark theme, say) don't mix in."""
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(ICON)))
    palette = QPalette(QColor("#dfe2e5"), QColor(METAL))
    role = QPalette.ColorRole
    for which, colour in (
        (role.WindowText, ENGRAVED), (role.Text, ENGRAVED), (role.ButtonText, ENGRAVED), (role.Base, "#f3f4f5"),
        (role.AlternateBase, "#e4e6e8"), (role.PlaceholderText, "#6d7278"), (role.Highlight, "#0e8f7f"),
        (role.HighlightedText, "#ffffff"), (role.Link, "#0b6f63"),
    ):
        palette.setColor(which, QColor(colour))
    for which in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, which, QColor("#6f7378"))
    app.setPalette(palette)


def paint_glass(painter, rect):
    """A smoked window set into the metal."""
    painter.setPen(QPen(QColor("#54585e"), 2))
    painter.setBrush(QColor(GLASS))
    painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 20, 20)


class Display(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("display")

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_glass(painter, self.rect())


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

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.scale = 1.0
        self.corner = None  # a widget sharing our top right corner
        bold, medium, normal = QFont.Weight.Bold, QFont.Weight.DemiBold, QFont.Weight.Normal
        self.station = _Line(self, 15, medium, DIM, 0)
        self.title = _Line(self, 38, bold, LIT, 4)
        self.artist = _Line(self, 23, normal, LIT, 3)
        self.album = _Line(self, 16, normal, DIM, 3)
        self.message = _Line(self, 15, normal, DIM, 6)
        self._lines = (self.station, self.title, self.artist, self.album, self.message)

    def changed(self):
        self.setAccessibleName(". ".join(line.text() for line in self._lines if line.text()))
        self.update()

    def arrange(self):
        """[(line, font, rect)] at the largest size that fits, and whether it does."""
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
                needed = QFontMetrics(font).boundingRect(room, Qt.TextFlag.TextWordWrap, line.text())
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
            painter.drawText(rect, Qt.TextFlag.TextWordWrap, line.text())


class Artwork(QWidget):
    """Album cover behind glass."""

    def __init__(self):
        super().__init__()
        self._pixmap = None
        self.set_scale(1.0)

    def set_scale(self, scale):
        self.setFixedSize(round(272 * scale), round(272 * scale))

    def show_image(self, data):
        pixmap = QPixmap()
        self._pixmap = pixmap if data and pixmap.loadFromData(data) else None
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        paint_glass(painter, self.rect())
        cover = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        shape = QPainterPath()
        shape.addRoundedRect(cover, 12, 12)
        painter.setClipPath(shape)
        if self._pixmap:
            painter.drawPixmap(cover.toRect(), self._pixmap)


class SegmentReadout(QWidget):
    """Seven-segment frequency, with the unlit segments faintly visible.

    Click it (or focus it) and type: 9 8 1 tunes to 98.1, 1 0 3 5 to 103.5. The last
    digit tunes at once; Enter accepts a whole number early, Escape cancels.
    """

    entered = Signal(int)  # Hz, not yet checked against the band

    def set_scale(self, scale):
        self._scale = scale
        width, height = 4 * (self.W + self.GAP) + 26, self.H + 22
        self.setFixedSize(round(width * scale), round(height * scale))

    #    0
    #  5   1
    #    6
    #  4   2
    #    3
    _DIGITS = {
        "0": "012345", "1": "12", "2": "01346", "3": "01236", "4": "1256",
        "5": "02356", "6": "023456", "7": "012", "8": "0123456", "9": "012356", " ": "",
    }
    W, H, GAP = 30, 54, 15

    def __init__(self):
        super().__init__()
        self._text = ""
        self._typed = None  # digits so far while editing, else None
        self.set_scale(1.0)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setToolTip("Click and type a frequency (F)")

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

    def _segments(self):
        w, h, t = self.W, self.H, 3.2  # t: half thickness
        g = 1.0

        def bar(x1, y1, x2, y2):
            if y1 == y2:
                points = ((x1 + g, y1), (x1 + g + t, y1 - t), (x2 - g - t, y1 - t),
                          (x2 - g, y1), (x2 - g - t, y1 + t), (x1 + g + t, y1 + t))
            else:
                points = ((x1, y1 + g), (x1 + t, y1 + g + t), (x1 + t, y2 - g - t),
                          (x1, y2 - g), (x1 - t, y2 - g - t), (x1 - t, y1 + g + t))
            return QPolygonF([QPointF(*p) for p in points])

        return (bar(0, 0, w, 0), bar(w, 0, w, h / 2), bar(w, h / 2, w, h), bar(0, h, w, h),
                bar(0, h / 2, 0, h), bar(0, 0, 0, h / 2), bar(0, h / 2, w, h / 2))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self._scale, self._scale)
        width, height = self.width() / self._scale, self.height() / self._scale
        editing = self._typed is not None
        painter.setPen(QPen(QColor(HOT if editing else DIM if self.hasFocus() else UNLIT), 1.5))
        painter.drawRoundedRect(QRectF(1, 1, width - 2, height - 2), 12, 12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.translate(10, 11)
        painter.shear(-0.08, 0)
        painter.translate(5, 0)
        segments = self._segments()
        cells = self._cells()
        cursor = max(len(cells.rstrip()), 1) if editing else None
        if editing and not self._typed:
            cursor = 1
        for i, digit in enumerate(cells):
            if i == 3:  # the decimal point sits before the last digit
                painter.setBrush(QColor(LIT if self._text else UNLIT))
                painter.drawEllipse(QPointF(-2, self.H), 3.4, 3.4)
                painter.translate(8, 0)
            for n, segment in enumerate(segments):
                painter.setBrush(QColor(HOT if i == cursor and n == 3 else LIT if str(n) in self._DIGITS[digit] else UNLIT))
                painter.drawPolygon(segment)
            painter.translate(self.W + self.GAP, 0)


class Lamp(QLabel):
    """A legend on the display that is either lit or barely visible."""

    def __init__(self, text):
        super().__init__(text)
        self.lit = None
        self._scale = 1.0
        self.set_lit(False)

    def set_scale(self, scale):
        self._scale = scale
        size, x, y = round(12 * scale), round(6 * scale), round(2 * scale)
        self.setStyleSheet(f"{self._colours} font-size: {size}px; font-weight: 700; border-radius: {y}px; padding: {y}px {x}px;")

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            colours = f"background: {HOT}; color: {GLASS};" if lit else f"background: {UNLIT}; color: #3f6a66;"
            self._colours = colours
            self.set_scale(self._scale)
            self.setAccessibleName(f"{self.text()} {'on' if lit else 'off'}")


class SignalMeter(QWidget):
    SEGMENTS = 10

    def __init__(self):
        super().__init__()
        self._bars = 0
        self.set_scale(1.0)

    def set_scale(self, scale):
        self._scale = scale
        self.setFixedSize(round(self.SEGMENTS * 11 * scale), round(14 * scale))

    def set_quality(self, db):
        # 6 dB is an empty channel; clean stereo needs the mid twenties.
        bars = min(max(round((db - 7) / 2), 0), self.SEGMENTS)
        self.setToolTip(f"Signal: {bars} of {self.SEGMENTS}")
        if bars != self._bars:
            self._bars = bars
            self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.scale(self._scale, self._scale)
        for i in range(self.SEGMENTS):
            painter.fillRect(i * 11, 0, 8, 14, QColor(LIT if i < self._bars else UNLIT))


class Dial(QWidget):
    """A tuning scale behind glass. Click or drag to tune."""

    tuned = Signal(int)

    def __init__(self):
        super().__init__()
        self.set_scale(1.0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Tuning dial")
        self.region = REGIONS["americas"]
        self.frequency = self.region.low
        self.stations = []
        self.presets = []

    def set_scale(self, scale):
        self._scale = scale
        self.setFixedHeight(round(92 * scale))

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
        height = 92
        paint_glass(painter, QRectF(0, 0, self._width(), height))
        font = QFont(self.font())
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        for tenth in range(round(self.region.low / 1e5), round(self.region.high / 1e5) + 1):
            if tenth % 5:
                continue
            x = self._x(tenth * 100_000)
            whole = tenth % 10 == 0
            painter.setPen(QPen(QColor(LIT if whole else DIM), 2 if whole else 1))
            painter.drawLine(QPointF(x, 38), QPointF(x, 52 if whole else 46))
            if tenth % 20 == 0:
                painter.drawText(QRectF(x - 25, 10, 50, 22), Qt.AlignmentFlag.AlignCenter, str(tenth // 10))

        painter.setPen(Qt.PenStyle.NoPen)
        for hz in self.stations:
            painter.setBrush(QColor(LIT))
            painter.drawRect(QRectF(self._x(hz) - 2, 60, 4, 8))
        for hz in self.presets:
            x = self._x(hz)
            painter.setBrush(QColor(HOT))
            painter.drawPolygon([QPointF(x - 5, 83), QPointF(x + 5, 83), QPointF(x, 74)])

        x = self._x(self.frequency)
        for width, alpha in ((13, 40), (7, 80)):
            painter.setBrush(QColor(255, 79, 123, alpha))
            painter.drawRect(QRectF(x - width / 2, 4, width, height - 8))
        painter.setBrush(QColor(HOT))
        painter.drawRect(QRectF(x - 1.5, 4, 3, height - 8))


class _LookupSignals(QObject):
    done = Signal(object, object, object)  # key, Song or None, artwork bytes; key None on failure


class _Lookup(QRunnable):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.signals = _LookupSignals()

    def run(self):
        try:
            song = songs.identify(*self.key)
        except OSError:
            self.signals.done.emit(None, None, None)
            return
        art = None
        if song and song.art_url:
            try:
                art = songs.fetch_art(song.art_url)
            except OSError:
                pass  # the song is still worth showing
        self.signals.done.emit(self.key, song, art)


class _Listen(QRunnable):
    """Asks Shazam about some audio. Key is the visit to a station it was heard on."""

    def __init__(self, visit, audio):
        super().__init__()
        self.visit, self.audio = visit, audio
        self.signals = _LookupSignals()

    def run(self):
        try:
            heard = shazam.recognise(self.audio)
        except OSError:
            heard = None
        art = None
        if heard and heard.song.art_url:
            try:
                art = songs.fetch_art(heard.song.art_url)
            except OSError:
                pass
        self.signals.done.emit(self.visit, heard, art)


class _SaveSignals(QObject):
    done = Signal(object, str)  # path or None, problem


class _Check(QRunnable):
    """Find out whether recordings can be saved in a folder."""

    def __init__(self, place):
        super().__init__()
        self.place = place
        self.signals = _SaveSignals()

    def run(self):
        try:
            places.check(self.place)
            self.signals.done.emit(self.place, "")
        except OSError as error:
            self.signals.done.emit(self.place, error.strerror or str(error))


class _Save(QRunnable):
    def __init__(self, take, folder):
        super().__init__()
        self.take, self.folder = take, folder
        self.signals = _SaveSignals()

    def run(self):
        problem = ""
        for folder in dict.fromkeys((self.folder, default_recordings_folder())):
            try:
                self.signals.done.emit(write_mp3(self.take, places.open_folder(folder)), problem)
                return
            except OSError as error:  # perhaps the network is down: don't lose the song
                problem = problem or error.strerror or str(error)
        self.signals.done.emit(None, problem)


def default_recordings_folder():
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.MusicLocation) + "/FM Radio"


def recordings_folder(config):
    return config.recordings or default_recordings_folder()


class Settings(OwnFrame, QDialog):
    def __init__(self, parent, config, gains, scale=1.0):
        super().__init__(parent)
        self.setObjectName("settings")
        self.setWindowTitle("Radio settings")
        self.region = QComboBox()
        for key, region in REGIONS.items():
            self.region.addItem(region.label, key)
        self.region.setCurrentIndex(list(REGIONS).index(config.region))

        self._gains = gains
        self._auto = QCheckBox("Set gain automatically")
        self._auto.setChecked(config.gain is None)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, max(len(gains) - 1, 0))
        self._slider.setMinimumWidth(220)
        self._value = QLabel()
        self._value.setMinimumWidth(56)
        start = config.gain if config.gain is not None else 30
        if gains:
            self._slider.setValue(min(range(len(gains)), key=lambda i: abs(gains[i] - start)))
        else:
            self._auto.setEnabled(False)
        self._auto.toggled.connect(self._refresh)
        self._slider.valueChanged.connect(self._refresh)
        row = QHBoxLayout()
        row.addWidget(self._slider)
        row.addWidget(self._value)

        form = QFormLayout()
        form.setSpacing(14)
        form.addRow("Region", self.region)
        form.addRow("Tuner gain", self._auto)
        form.addRow("", row)
        self.shazam = QCheckBox("Identify songs by sound with Shazam")
        self.shazam.setChecked(config.shazam and shazam.available())
        self.shazam.setEnabled(shazam.available())
        form.addRow("Songs", self.shazam)
        about = QLabel(
            "Used only when a station sends no song information. Sends a fingerprint of the "
            "audio to Shazam. It's an unofficial connection, so it may stop working."
            if shazam.available()
            else f"Unavailable: the shazamio package is missing. Run this, then restart the radio:\n"
            f"{sys.executable} -m pip install shazamio"
        )
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("", about)
        self.folder = recordings_folder(config)
        self._folder_box = QLineEdit(self.folder)
        self._folder_box.setAccessibleName("Recordings folder")
        self._folder_box.setToolTip("A folder, or a network address such as smb://server/share")
        self._folder_box.setCursorPosition(0)
        self._folder_box.editingFinished.connect(lambda: self._set_folder(self._folder_box.text()))
        self._folder_state = QLabel()
        self._folder_state.setWordWrap(True)
        self._folder_state.hide()
        change = QPushButton("Browse")
        change.setAutoDefault(False)
        change.clicked.connect(self._choose_folder)
        self._folder_box.setMinimumWidth(round(280 * scale))
        place = QHBoxLayout()
        place.addWidget(self._folder_box, 1)
        place.addWidget(change)
        form.addRow("Recordings", place)
        form.addRow("", self._folder_state)
        self._menu_button = QPushButton("Add to application menu")
        self._menu_button.setAutoDefault(False)
        self._menu_button.clicked.connect(self._add_to_menu)
        form.addRow("Desktop", self._menu_button)
        hint = QLabel("If a strong local station spills over others, lower the gain.")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Close).setIcon(QIcon())  # Plasma adds one
        titlebar = TitleBar(dialog=True)
        titlebar.set_scale(scale)
        layout = QVBoxLayout()
        layout.setContentsMargins(30, 12, 30, 28)
        layout.setSpacing(16)
        layout.addWidget(titlebar)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(buttons)
        body = Body()
        body.setLayout(layout)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.addWidget(body)
        self.take_over_frame(body, titlebar)
        self._refresh()

    def _add_to_menu(self):
        try:
            launcher.install()
            self._menu_button.setText("Added")
            self._menu_button.setEnabled(False)
        except OSError as error:
            self._menu_button.setText(f"Couldn't add it: {error.strerror}")

    def _choose_folder(self):
        if "://" in self.folder:
            start = QUrl(self.folder)
        else:  # the folder itself isn't created until something is saved
            path = Path(self.folder)
            start = QUrl.fromLocalFile(str(next(p for p in (path, *path.parents) if p.is_dir())))
        chosen = QFileDialog.getExistingDirectoryUrl(self, "Folder for recorded songs", start)
        if not chosen.isEmpty():
            self._set_folder(chosen.toLocalFile() if chosen.isLocalFile() else chosen.toString())

    def _set_folder(self, text):
        folder = places.address(text)
        if not folder:
            self._show_folder_state("Enter a full path, or an address such as smb://server/share.")
            return
        self._folder_box.setText(folder)
        if folder == self.folder:
            return
        self.folder = folder
        self._show_folder_state("Checking…")
        self._check = _Check(folder)
        self._check.signals.done.connect(self._on_checked)
        QThreadPool.globalInstance().start(self._check)

    def _on_checked(self, folder, problem):
        if folder == self.folder:
            self._show_folder_state(f"Can't save here: {problem}." if problem else "Recordings will be saved here.")

    def showEvent(self, event):
        super().showEvent(event)
        self._make_room()

    def _make_room(self):
        """Fit the wrapped text, which adjustSize() underestimates."""
        self.layout().activate()
        self.resize(self.width(), max(self.height(), self.layout().totalHeightForWidth(self.width())))

    def _show_folder_state(self, words):
        self._folder_state.setText(words)
        self._folder_state.show()
        self._make_room()

    @property
    def gain(self):
        return None if self._auto.isChecked() or not self._gains else self._gains[self._slider.value()]

    def _refresh(self):
        self._slider.setEnabled(not self._auto.isChecked())
        self._value.setText("Auto" if self.gain is None else f"{self.gain:.1f} dB")


class Window(OwnFrame, QMainWindow):
    DESIGN = (970, 590)  # the size all measurements are given for; everything scales from here
    PRESET_ROW = 50  # extra height for the second row
    MAX_PRESETS = 10
    SONG_LIFETIME = 8 * 60  # seconds without the station repeating it
    NAME_STEADY = 8  # seconds a station name must hold still to be believed
    UNSURE_FOR = 15  # seconds an unconfirmed song must last to replace a confirmed one
    LISTEN_AFTER = 20  # seconds the station gets to name the song itself
    LISTEN_EVERY = 60  # seconds between Shazam lookups

    _event = Signal(str, object)

    def __init__(self, config, make_radio):
        super().__init__()
        self.config = config
        self._gains = []
        self._info = RdsInfo()
        self._song = None
        self._song_seen = 0.0
        self._visit = 0  # counts station changes, to spot late answers
        self._quality = 0.0
        self._letters_confirmed = False
        self._names = set()  # every RDS name this station has sent
        self._by_ear = False  # the current song came from Shazam
        self._listening = False
        self._misses = 0
        self._text_since = None  # history position where the current radio text appeared
        self._note = ""  # passing news about recordings
        self._saves = set()
        self.recorder = Recorder(self._save_take)
        self._known = {}  # lookup key -> (song, art)
        self._pending = None
        self._running = False
        self._muted = False
        self._event.connect(self._on_event)
        self.radio = make_radio(config, self._event.emit)

        self.setWindowTitle(f"FM Radio {__version__}")
        self._scale = 0.0
        self._build()
        self.resize(1280, 780)
        if config.window:
            self.restoreGeometry(QByteArray.fromBase64(config.window.encode()))
        self._rescale()
        self._shortcuts()

        # RT+ tags usually trail the text by a moment; wait for both.
        self._lookup_timer = QTimer(self, singleShot=True, interval=1500)
        self._lookup_timer.timeout.connect(self._look_up)
        self._expiry = QTimer(self, interval=10_000)
        self._expiry.timeout.connect(self._expire_song)
        self._expiry.start()
        self._name_timer = QTimer(self, singleShot=True, interval=self.NAME_STEADY * 1000)
        self._name_timer.timeout.connect(self._on_name_steady)
        self._note_timer = QTimer(self, singleShot=True, interval=10_000)
        self._note_timer.timeout.connect(lambda: self._show_note(""))
        self._record_timer = QTimer(self, interval=1_000)
        self._record_timer.timeout.connect(self.recorder.tick)
        self._record_timer.start()
        self._listen_timer = QTimer(self, interval=2_000)
        self._listen_timer.timeout.connect(self._listen)
        self._listen_timer.start()
        self._apply_region()
        self._show_frequency(config.frequency)
        self._show_presets()
        self.power()

    # --- layout ---

    def _build(self):
        def button(name, tip, action):
            widget = QToolButton()
            widget.setIcon(icon(name))
            widget.setToolTip(tip)
            widget.setAccessibleName(tip)
            widget.clicked.connect(action)
            return widget

        self._tracks = []
        self.art = Artwork()
        self.playing = NowPlaying()
        self.station, self.title = self.playing.station, self.playing.title
        self.artist, self.album, self.text = self.playing.artist, self.playing.album, self.playing.message
        self.retry = QPushButton("Try again")
        self.retry.clicked.connect(self.power)
        self.retry.hide()
        self.frequency = SegmentReadout()
        self.frequency.entered.connect(self.enter_frequency)
        unit = QLabel("MHz")
        unit.setObjectName("unit")
        self.stereo_lamp, self.rds_lamp = Lamp("STEREO"), Lamp("RDS")
        self.rec_lamp = Lamp("REC")
        self.meter = SignalMeter()
        lamps = QHBoxLayout()
        lamps.setSpacing(6)
        lamps.addWidget(self.stereo_lamp)
        lamps.addWidget(self.rds_lamp)
        lamps.addWidget(self.rec_lamp)
        lamps.setContentsMargins(0, 0, 0, 0)
        lamps.insertWidget(0, self.meter)
        self.corner = QWidget()
        self.corner.setLayout(lamps)
        self.spectrum = Spectrum(lambda: self.radio.history if self._running else None, GLASS, UNLIT, LIT, HOT)
        readout = QHBoxLayout()
        readout.setSpacing(6)
        readout.addWidget(self.frequency, alignment=Qt.AlignmentFlag.AlignBottom)
        readout.addWidget(unit, alignment=Qt.AlignmentFlag.AlignBottom)
        readout.addSpacing(14)
        readout.addWidget(self.spectrum, 1)
        self.playing.corner = self.corner
        top = QGridLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self.playing, 0, 0)
        top.addWidget(self.corner, 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)

        display = Display()
        words = QVBoxLayout(display)
        words.setContentsMargins(22, 18, 22, 18)
        words.setSpacing(4)
        words.addLayout(top, 1)
        words.addWidget(self.retry, alignment=Qt.AlignmentFlag.AlignLeft)
        words.addLayout(readout)
        now = QHBoxLayout()
        now.setSpacing(14)
        now.addWidget(self.art, alignment=Qt.AlignmentFlag.AlignTop)
        now.addWidget(display, 1)

        self.dial = Dial()
        self.dial.tuned.connect(self.tune)

        self.seek_buttons = [
            button("seek-down", "Previous station (Shift+Left)", lambda: self.seek(-1)),
            button("seek-up", "Next station (Shift+Right)", lambda: self.seek(1)),
        ]
        self.step_buttons = [
            button("step-down", "Tune down (Left)", lambda: self.step(-1)),
            button("step-up", "Tune up (Right)", lambda: self.step(1)),
        ]
        self.scan_button = QPushButton("Scan for stations")
        self.scan_button.clicked.connect(self.scan)
        self.save_button = QPushButton("Save preset")
        self.save_button.clicked.connect(self.toggle_preset)
        self.record_button = button("record", "Record songs (R)", self.toggle_record)
        self.record_button.setCheckable(True)
        self.settings_button = QPushButton("Settings")
        self.settings_button.clicked.connect(self.open_settings)
        self.mute_button = button("volume", "Mute (M)", self.toggle_mute)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(self.config.volume * 100))
        self.volume.setAccessibleName("Volume")
        self.volume.valueChanged.connect(self._volume_changed)
        self.power_button = button("power", "Turn off", self.power)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(self._track(self.seek_buttons[0], *self.step_buttons, self.seek_buttons[1]))
        controls.addWidget(self.scan_button)
        controls.addWidget(self.save_button)
        controls.addWidget(self.record_button)
        controls.addStretch()
        controls.addWidget(self._track(self.mute_button, self.volume, margin=16))
        controls.addWidget(self.settings_button)
        controls.addWidget(self.power_button)

        self.preset_grid = QGridLayout()
        self.preset_grid.setSpacing(6)
        for column in range(5):
            self.preset_grid.setColumnStretch(column, 1)
        self.hint = QLabel("Save a station and it appears here.")

        root = QVBoxLayout()
        root.setContentsMargins(30, 12, 30, 28)
        root.setSpacing(14)
        self.titlebar = TitleBar()
        root.addWidget(self.titlebar)
        root.addLayout(now, 1)
        root.addWidget(self.dial)
        root.addLayout(controls)
        root.addWidget(self.hint)
        root.addLayout(self.preset_grid)
        self._spacings = [(box, box.spacing(), box.contentsMargins()) for box in (
            root, now, words, readout, lamps, controls, self.preset_grid,
            *(track.layout() for track in self._tracks))]
        body = Body()
        body.setLayout(root)
        self.setCentralWidget(body)
        self.take_over_frame(body, self.titlebar)
        body.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        body.setFocus()  # not the frequency readout, which would capture the preset keys

    def _track(self, *widgets, margin=6):
        """Controls sunk into a dark capsule."""
        track = QFrame()
        track.setObjectName("track")
        self._tracks.append(track)
        row = QHBoxLayout(track)
        row.setContentsMargins(6, 0, margin, 0)
        row.setSpacing(6)
        for widget in widgets:
            row.addWidget(widget)
        return track

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self):
        """Grow everything together, so the radio fills whatever window it is given."""
        width, height = self.DESIGN
        if len(self.config.presets) > 5:
            height += self.PRESET_ROW
        self.setMinimumSize(width, height)
        scale = min(self.width() / width, self.height() / height)
        scale = max(1.0, int(scale * 100) / 100)
        if scale == self._scale:
            return
        self._scale = self.playing.scale = scale
        self.setStyleSheet(style_at(scale))
        for widget in (self.art, self.frequency, self.stereo_lamp, self.rds_lamp, self.rec_lamp, self.meter, self.dial, self.spectrum):
            widget.set_scale(scale)
        self.titlebar.set_scale(scale)
        for button in (*self.seek_buttons, *self.step_buttons, self.record_button, self.mute_button, self.power_button):
            button.setIconSize(QSize(round(22 * scale), round(22 * scale)))
        for track in self._tracks:
            track.setFixedHeight(round(54 * scale))
        self.volume.setFixedWidth(round(130 * scale))
        for box, spacing, m in self._spacings:
            box.setSpacing(round(spacing * scale))
            box.setContentsMargins(*(round(side * scale) for side in (m.left(), m.top(), m.right(), m.bottom())))

    def _shortcuts(self):
        keys = {
            "Left": lambda: self.step(-1), "Right": lambda: self.step(1),
            "Shift+Left": lambda: self.seek(-1), "Shift+Right": lambda: self.seek(1),
            "Up": lambda: self.volume.setValue(self.volume.value() + 5),
            "Down": lambda: self.volume.setValue(self.volume.value() - 5),
            "M": self.toggle_mute, "F": self.frequency.edit, "R": self.toggle_record, "Ctrl+Q": self.close,
        }
        for i in range(self.MAX_PRESETS):
            keys[str((i + 1) % 10)] = lambda i=i: self._tune_preset(i)
        for key, action in keys.items():
            QShortcut(QKeySequence(key), self, activated=action)

    # --- actions ---

    def power(self):
        if self._running:
            self.radio.stop()
            self._set_running(False)
            self._forget_station()
            self._show_words("", "Radio is off")
        else:
            self._set_running(True)
            self._forget_station()
            self._show_words("", "Starting…")
            self.radio.start()

    def _set_running(self, running):
        self._running = running
        self.retry.hide()
        tip = "Turn off" if running else "Turn on"
        self.power_button.setToolTip(tip)
        self.power_button.setAccessibleName(tip)
        for widget in (*self.seek_buttons, self.scan_button):
            widget.setEnabled(running)
        if not running:
            self.stereo_lamp.set_lit(False)
            self.rds_lamp.set_lit(False)
            self.meter.set_quality(0)
            self.scan_button.setText("Scan for stations")

    def tune(self, hz):
        region = REGIONS[self.config.region]
        self._show_frequency(min(max(hz, region.low), region.high))
        self._forget_station()
        self.config.frequency = self.dial.frequency
        if self._running:
            self.radio.tune(self.dial.frequency)
            self._refresh()

    def enter_frequency(self, hz):
        region = REGIONS[self.config.region]
        if not region.low <= hz <= region.high:
            self.text.setText(f"Enter a frequency from {mhz(region.low)} to {mhz(region.high)}.")
            return
        self.frequency.clearFocus()  # digits select presets again
        self.tune(region.low + round((hz - region.low) / region.step) * region.step)

    def step(self, direction):
        region = REGIONS[self.config.region]
        hz = self.config.frequency + direction * region.step
        self.tune(region.low if hz > region.high else region.high if hz < region.low else hz)

    def seek(self, direction):
        if self._running:
            self._forget_station()
            self._show_words("", "Looking for the next station…")
            self.radio.seek(direction)

    def scan(self):
        if self._running:
            self.scan_button.setEnabled(False)
            self.scan_button.setText("Scanning 0%")
            self.radio.scan()

    def toggle_mute(self):
        self._muted = not self._muted
        self.mute_button.setIcon(icon("muted" if self._muted else "volume"))
        self.mute_button.setToolTip("Unmute (M)" if self._muted else "Mute (M)")
        self.radio.set_volume(self.config.volume, self._muted)

    def toggle_record(self):
        on = not self.recorder.enabled
        self.recorder.set_enabled(on)
        self.record_button.setChecked(on)
        self.record_button.setToolTip("Stop recording (R)" if on else "Record songs (R)")
        self.rec_lamp.set_lit(on)
        self._refresh_message()

    def _save_take(self, take):
        # By now the station has had the longest time to name itself.
        take.station = f"{mhz(self.config.frequency)} {self._station_name() or 'FM'}"
        job = _Save(take, recordings_folder(self.config))
        self._saves.add(job)
        job.signals.done.connect(lambda path, problem: self._on_saved(job, path, problem))
        QThreadPool.globalInstance().start(job)

    def _on_saved(self, job, path, problem):
        self._saves.discard(job)
        if path and problem:
            self._show_note(f"Couldn't use your recordings folder ({problem}). Saved in {path.parent} instead.")
        else:
            self._show_note(f"Saved {'in partial: ' if path.parent.parent.name == PARTIAL else ''}{path.name}" if path else f"Couldn't save the recording: {problem}")

    def _show_note(self, note):
        self._note = note
        self._refresh_message()
        if note:
            self._note_timer.start()

    def _volume_changed(self, value):
        self.config.volume = value / 100
        if self._muted and value:
            self.toggle_mute()
        self.radio.set_volume(self.config.volume, self._muted)

    def toggle_preset(self):
        key = str(self.config.frequency)
        if key in self.config.presets:
            del self.config.presets[key]
        elif len(self.config.presets) < self.MAX_PRESETS:
            self.config.presets[key] = self._station_name()
        self._save()
        self._show_presets()

    def _tune_preset(self, index):
        keys = sorted(self.config.presets, key=int)
        if index < len(keys):
            self.tune(int(keys[index]))
        self._show_presets()

    def open_settings(self):
        dialog = Settings(self, self.config, self._gains, self._scale)
        dialog.exec()
        if dialog.gain != self.config.gain:
            self.config.gain = dialog.gain
            self.radio.set_gain(dialog.gain)
        if dialog.folder != recordings_folder(self.config):
            self.config.recordings = dialog.folder
        if dialog.shazam.isEnabled():
            self.config.shazam = dialog.shazam.isChecked()
        if dialog.region.currentData() != self.config.region:
            self.config.region = dialog.region.currentData()
            self.config.stations = []
            self.radio.set_region(self.config.region)
            self._apply_region()
            region = REGIONS[self.config.region]
            steps = round((self.config.frequency - region.low) / region.step)
            self.tune(region.low + steps * region.step)
        self._save()

    def closeEvent(self, event):
        self.recorder.leave()
        self.radio.stop()
        if self._saves:
            self.hide()
            QThreadPool.globalInstance().waitForDone(60_000)
        self.config.window = self.saveGeometry().toBase64().data().decode()
        self._save()
        super().closeEvent(event)

    def _save(self):
        try:
            self.config.save()
        except OSError as error:
            self.text.setText(f"Couldn't save settings: {error.strerror}")

    # --- radio events ---

    def _on_event(self, name, value):
        if not self._running:
            return
        if name == "failed":
            self.radio.stop()
            self._set_running(False)
            self._forget_station()
            self._show_words("", "The radio isn't running", value)
            self.retry.show()
        elif name == "opened":
            self._gains = value
        elif name == "tuned":
            self._show_frequency(value)
            self._forget_station()  # first, as it may save a song from the previous frequency
            self.config.frequency = value
            self.recorder.tune(self.radio.history)
            self._refresh()
        elif name == "status":
            self.meter.set_quality(value.quality)
            self.stereo_lamp.set_lit(value.stereo)
            self.rds_lamp.set_lit(value.rds)
            self._quality = value.quality
        elif name == "rds":
            self._on_rds(value)
        elif name == "scanning":
            self.scan_button.setEnabled(value >= 1)
            self.scan_button.setText("Scan for stations" if value >= 1 else f"Scanning {value:.0%}")
        elif name == "stations":
            self.config.stations = self.dial.stations = value
            self.dial.update()
            self._save()
        elif name == "notice":
            self.text.setText(value)

    def _on_name_steady(self):
        if len(self._names) == 1:
            self._name = self._info.name
            self._name_preset()
            self._refresh()

    def _name_preset(self):
        key = str(self.config.frequency)
        letters = call_sign(self._info.pi)
        if letters and self.config.presets.get(key) == letters != self._station_name():
            self.config.presets[key] = ""  # saved by a version that believed uncertain call signs
            self._show_presets()
        if key in self.config.presets and not self.config.presets[key] and self._station_name():
            self.config.presets[key] = self._station_name()
            self._show_presets()

    def _on_rds(self, info):
        if info.name and info.name not in self._names:
            # Many stations scroll messages through the name, eight letters at a time.
            # One that changes is not a name, so don't show it.
            self._names.add(info.name)
            self._name = ""
            self._name_timer.start()
        letters = call_sign(info.pi)
        if letters and (call_sign_is_certain(info.pi) or letters in f"{info.name} {info.text}".upper()):
            self._letters_confirmed = True
        changed = (info.text, info.title, info.artist) != (self._info.text, self._info.title, self._info.artist)
        if info.text != self._info.text:
            position = self.radio.history.position
            self._text_since = position if self._info.text else None  # the first may be mid-song
            self.recorder.off_air(position)
        self._info = info
        if changed:
            self._lookup_timer.start()
        self._name_preset()
        self._refresh()

    # --- songs ---

    def _look_up(self):
        key = (self._info.text, self._info.title, self._info.artist)
        if key in self._known:
            self._show_song(key)
        elif songs.guesses(*key):
            self._pending = key
            job = _Lookup(key)
            job.signals.done.connect(self._on_lookup)
            self._job = job  # keeps the signal object alive
            QThreadPool.globalInstance().start(job)

    def _on_lookup(self, key, song, art):
        if key is None:  # offline or throttled: try again shortly
            QTimer.singleShot(30_000, self._look_up)
            return
        if len(self._known) > 50:
            self._known.pop(next(iter(self._known)))
        self._known[key] = (song, art)
        if key == self._pending:
            self._show_song(key)

    def _still_on(self, key):
        return key == (self._info.text, self._info.title, self._info.artist)

    def _show_song(self, key, sure=False):
        song, art = self._known[key]
        if song is None:
            return  # a slogan between songs: leave the current song up
        if not song.art_url and self._song and self._song.art_url and not sure:
            # Tagged as a song but not in the catalogue. Often an advert, so let it prove itself.
            QTimer.singleShot(self.UNSURE_FOR * 1000, lambda: self._still_on(key) and self._show_song(key, True))
            return
        self._song, self._song_seen, self._by_ear = song, time.monotonic(), False
        self.recorder.heard(song, art, self._source(), self._text_since)
        self.art.show_image(art)
        self._refresh()

    def _listen(self):
        """Identify by sound, if enabled and the station isn't naming songs itself."""
        wanted = self._running and self.config.shazam and (self._song is None or self._by_ear)
        if not wanted or self._listening or time.monotonic() < self._listen_at or self._quality < 13:
            return
        clip = self.radio.history.latest(shazam.SECONDS)
        if clip is None:
            return
        self._clip_at, audio = clip
        self._listening = True
        self._listen_at = time.monotonic() + self.LISTEN_EVERY
        self._listener = _Listen(self._visit, audio)
        self._listener.signals.done.connect(self._on_heard)
        QThreadPool.globalInstance().start(self._listener)

    def _on_heard(self, visit, heard, art):
        self._listening = False
        if visit != self._visit or (self._song and not self._by_ear):
            return  # retuned, or the station named the song meanwhile
        if heard:
            self._misses = 0
            self._song, self._by_ear = heard.song, True
            start = self._clip_at - round(heard.offset * AUDIO_RATE)
            self.recorder.heard(heard.song, art, self._source(), start, exact=True)
        else:
            self._misses += 1
            if self._by_ear:
                self.recorder.off_air(self._clip_at)
            if self._misses < 2 or not self._song:
                return  # one miss may just be talk over the music
            self._song = None
        self.art.show_image(art)
        self._refresh()

    def _expire_song(self):
        key = (self._info.text, self._info.title, self._info.artist)
        if self._known.get(key, (None,))[0]:
            self._song_seen = time.monotonic()  # still on air
        elif self._song and not self._by_ear and time.monotonic() - self._song_seen > self.SONG_LIFETIME:
            self._song = None
            self.art.show_image(None)
            self._refresh()

    # --- display ---

    def _source(self):
        """Where a recording came from, for its comment tag."""
        name = self._station_name()
        when = time.strftime("%Y-%m-%d %H:%M")
        return f"Recorded from {name + ' ' if name else ''}{mhz(self.config.frequency)} FM, {when}"

    def _forget_station(self):
        self.recorder.leave()
        self._text_since = None
        self._info = RdsInfo()
        self._song = self._pending = None
        self._visit += 1
        self._misses = 0
        self._by_ear = False
        self._quality = 0.0
        self._names = set()
        self._name = ""
        self._letters_confirmed = False
        self._name_timer.stop()
        self._listen_at = time.monotonic() + self.LISTEN_AFTER
        self._lookup_timer.stop()
        self.art.show_image(None)
        self.text.clear()

    def _station_name(self):
        letters = call_sign(self._info.pi) if REGIONS[self.config.region].rbds else None
        if letters and not self._letters_confirmed:
            letters = None
        return letters or self._name

    def _refresh(self):
        info = self._info
        genres = PTY_RBDS if REGIONS[self.config.region].rbds else PTY_RDS
        name = self._station_name()
        display = self._name if self._name.replace(" ", "")[:4] != name.replace(" ", "")[:4] else ""
        station = "  ·  ".join(filter(None, (name, display, genres[info.pty])))
        if self._song:
            self._show_words(station, self._song.title, self._song.artist, self._song.album)
        else:
            station = "  ·  ".join(filter(None, (display, genres[info.pty])))  # the name is the title
            self._show_words(station, name or f"{mhz(self.config.frequency)} FM")
        self._refresh_message()

    def _refresh_message(self):
        if self._note:
            self.text.setText(self._note)
        elif self._song:  # the station's own text would only repeat it, or change under it
            self.text.setText("Identified by Shazam" if self._by_ear else "")
        elif self.recorder.enabled and self._running:
            self.text.setText("Recording starts when a song is identified")
        else:
            self.text.setText(self._info.text.strip())

    def _show_words(self, station, title, artist="", album=""):
        for widget, words in ((self.station, station), (self.title, title), (self.artist, artist), (self.album, album)):
            widget.setText(words)

    def _show_frequency(self, hz):
        self.frequency.setText(mhz(hz))
        self.dial.frequency = hz
        self.dial.update()
        for hz_key, chip in getattr(self, "_chips", {}).items():
            chip.setChecked(int(hz_key) == hz)
        self._show_save_button()

    def _show_save_button(self):
        saved = str(self.dial.frequency) in self.config.presets
        full = len(self.config.presets) >= self.MAX_PRESETS
        self.save_button.setText("Remove preset" if saved else "Save preset")
        self.save_button.setEnabled(saved or not full)
        self.save_button.setToolTip("" if saved or not full else "All 10 presets are in use. Remove one first.")

    def _show_presets(self):
        while item := self.preset_grid.takeAt(0):
            item.widget().deleteLater()
        self._chips = {}
        keys = sorted(self.config.presets, key=int)
        for i, key in enumerate(keys):
            name = self.config.presets[key]
            chip = QPushButton(f"{mhz(int(key))}   {name}".strip().replace("&", "&&"))
            chip.setCheckable(True)
            chip.setChecked(int(key) == self.dial.frequency)
            chip.setToolTip(f"Press {(i + 1) % 10}")
            chip.clicked.connect(lambda _checked, i=i: self._tune_preset(i))
            self.preset_grid.addWidget(chip, i // 5, i % 5)
            self._chips[key] = chip
        self.hint.setVisible(not keys)
        self._rescale()
        self.dial.presets = [int(key) for key in keys]
        self.dial.update()
        self._show_save_button()

    def _apply_region(self):
        self.dial.region = REGIONS[self.config.region]
        self.dial.stations = self.config.stations
        self.dial.update()
