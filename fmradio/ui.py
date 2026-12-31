"""The window: its layout, and what the controls do."""

import sys
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QFileSystemWatcher, QObject, QRunnable, QSize, Qt, QThreadPool, QStandardPaths, QTimer, QUrl, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QScrollArea, QSlider, QToolButton, QVBoxLayout, QWidget,
)

from . import __version__, launcher, places, plasma, shazam, songs
from .audio import RATE as AUDIO_RATE
from .config import REGIONS
from .graphs import BandView, ScopeView
from .rds import PTY_RBDS, PTY_RDS, RdsInfo, call_sign, call_sign_is_certain
from .record import PARTIAL, Recorder, write_mp3
from .themes import COLOURS, theme_for
from .widgets import Artwork, NowPlaying, Readout, SignalMeter, Status, dress, icon, mhz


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


class Settings(QDialog):
    REDRESS = 2  # the result when new colours were picked: apply it, then open again

    def __init__(self, parent, config, gains):
        super().__init__(parent)
        self.setObjectName("settings")
        self.setWindowTitle("Radio settings")
        self.colour = QComboBox()
        for key, label in COLOURS.items():
            self.colour.addItem(label, key)
        self.colour.setCurrentIndex(max(self.colour.findData(config.colour), 0))
        self.colour.activated.connect(lambda: self.done(self.REDRESS))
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
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)  # as Plasma's forms do
        form.addRow("Colours", self.colour)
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
        self._folder_box.setMinimumWidth(280)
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
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 12)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(buttons)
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


class Window(QMainWindow):
    DESIGN = (970, 590)  # the size all measurements are given for; everything scales from here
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
        self._art = None  # the cover on show
        self._heard = {}  # frequency -> name, for stations heard since starting
        self._event.connect(self._on_event)
        self.radio = make_radio(config, self._event.emit)

        self._desktop = QFileSystemWatcher(self)
        self._desktop_timer = QTimer(self, singleShot=True, interval=500)
        self._desktop_timer.timeout.connect(self._on_desktop_changed)
        self._desktop.fileChanged.connect(lambda _path: self._desktop_timer.start())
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
        self._fill_in()
        self.power()

    def _fill_in(self):
        """Show the settings on newly made controls."""
        self._watch_desktop()
        self._apply_region()
        self._show_frequency(self.config.frequency)
        self._show_presets()

    def _watch_desktop(self):
        """Follow Plasma when its colours change, by hand or for the night."""
        files = [str(path) for path in plasma.settings_files() if path.is_file()]
        for path in files:
            if path not in self._desktop.files():
                self._desktop.addPath(path)

    def _on_desktop_changed(self):
        self._watch_desktop()  # the file was probably replaced by a new one
        if QApplication.activeModalWidget() is None and theme_for(self.config) != self.theme:
            launcher.repair()
            self._redress()

    def _redress(self):
        """Change to the colours now chosen, without interrupting the radio."""
        lamps = [lamp.lit for lamp in (self.stereo_lamp, self.rds_lamp, self.rec_lamp)]
        said = [line.text() for line in (self.station, self.title, self.artist, self.album, self.text)]
        failed, scan = not self.retry.isHidden(), (self.scan_button.text(), self.scan_button.isEnabled())
        self._build()
        self._scale = 0.0
        self._fill_in()
        self._set_running(self._running)
        for lamp, lit in zip((self.stereo_lamp, self.rds_lamp, self.rec_lamp), lamps):
            lamp.set_lit(lit)
        for line, words in zip((self.station, self.title, self.artist, self.album, self.text), said):
            line.setText(words)
        self.scan_button.setText(scan[0])
        self.scan_button.setEnabled(scan[1])
        self.meter.set_quality(self._quality)
        self.record_button.setChecked(self.recorder.enabled)
        self._show_mute()
        self.art.show_image(self._art)
        self.retry.setVisible(failed)
        self.centralWidget().show()
        self.centralWidget().setFocus()

    # --- layout ---

    def _build(self):
        """Make the controls in the current colours, then lay them out."""
        theme = self.theme = theme_for(self.config)
        dress(QApplication.instance(), theme)
        self.setStyleSheet(theme.style)
        self.radio.scope.wanted = True

        def button(name, tip, action):
            widget = QToolButton()
            widget.setIcon(icon(name, theme))
            widget.setToolTip(tip)
            widget.setAccessibleName(tip)
            widget.setIconSize(QSize(22, 22))
            widget.clicked.connect(action)
            return widget

        self.art = Artwork()
        self.playing = NowPlaying(theme)
        self.station, self.title = self.playing.station, self.playing.title
        self.artist, self.album, self.text = self.playing.artist, self.playing.album, self.playing.message
        self.retry = QPushButton("Try again")
        self.retry.clicked.connect(self.power)
        self.retry.hide()
        self.frequency = Readout(theme)
        self.frequency.entered.connect(self.enter_frequency)
        self.frequency.stepped.connect(self.step)
        self.stereo_lamp, self.rds_lamp = Status("Stereo", theme), Status("RDS", theme)
        self.rec_lamp = Status("Recording", theme, theme.warning, hide=True)
        self.meter = SignalMeter(theme)
        self.dial = BandView(theme, self.radio.scope)
        self.scope_view = ScopeView(theme, self.radio.scope)
        for graph in (self.dial, self.scope_view):
            graph.tuned.connect(self.tune)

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
        self.settings_button = button("settings", "Settings", self.open_settings)
        self.mute_button = button("volume", "Mute (M)", self.toggle_mute)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(round(self.config.volume * 100))
        self.volume.setAccessibleName("Volume")
        self.volume.setFixedWidth(130)
        self.volume.valueChanged.connect(self._volume_changed)
        self.power_button = button("power", "Turn off", self.power)

        self.preset_grid = QGridLayout()
        self.hint = QLabel("Scan to find stations, or save the ones you like.")
        body = QWidget()
        body.setLayout(self._arrange())
        self.setCentralWidget(body)
        body.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        body.setFocus()  # not the frequency readout, which would capture the preset keys

    def _arrange(self):
        """Like a Plasma program: a toolbar, a side panel, and panes edge to edge."""
        bar = QFrame()
        bar.setObjectName("tools")
        tools = QHBoxLayout(bar)
        tools.setContentsMargins(6, 4, 6, 4)
        tools.setSpacing(2)
        for item in (self.power_button, 10, self.seek_buttons[0], self.step_buttons[0], self.frequency, self.step_buttons[1], self.seek_buttons[1],
                     10, self.record_button, None, self.mute_button, self.volume, 6, self.settings_button):
            if item is None:
                tools.addStretch()
            elif isinstance(item, int):
                tools.addSpacing(item)
            else:
                tools.addWidget(item)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("stations")
        self.sidebar.setFixedWidth(200)
        heading = QLabel("Stations")
        heading.setObjectName("heading")
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        rows = QWidget()
        rows.setObjectName("list")
        column = QVBoxLayout(rows)
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(self.preset_grid)
        column.addStretch()
        self.preset_grid.setSpacing(0)
        scroller = QScrollArea()
        scroller.setWidget(rows)
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroller.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        foot = QFrame()
        foot.setObjectName("foot")
        keys = QVBoxLayout(foot)
        keys.setContentsMargins(6, 6, 6, 6)
        keys.setSpacing(6)
        keys.addWidget(self.save_button)
        keys.addWidget(self.scan_button)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(0, 0, 1, 0)
        side.setSpacing(0)
        side.addWidget(heading)
        side.addWidget(self.hint)
        side.addWidget(scroller, 1)
        side.addWidget(foot)

        status = QHBoxLayout()
        for item in (self.rec_lamp, self.stereo_lamp, self.rds_lamp, self.meter):
            status.addWidget(item)
        status.setContentsMargins(0, 0, 0, 0)
        status.setSpacing(12)
        self.corner = QWidget()
        self.corner.setLayout(status)
        self.playing.corner = self.corner
        said = QGridLayout()
        said.setRowStretch(0, 1)
        said.addWidget(self.playing, 0, 0)
        said.addWidget(self.corner, 0, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        said.addWidget(self.retry, 1, 0, Qt.AlignmentFlag.AlignLeft)
        card = QFrame()
        card.setObjectName("card")
        now = QHBoxLayout(card)
        now.setContentsMargins(12, 12, 12, 12)
        now.setSpacing(16)
        now.addWidget(self.art)
        now.addLayout(said, 1)

        panes = QVBoxLayout()
        panes.setSpacing(1)  # the window shows through as a separator
        panes.addWidget(card)
        panes.addWidget(self.scope_view, 1)
        panes.addWidget(self.dial)
        middle = QHBoxLayout()
        middle.setSpacing(0)
        middle.addWidget(self.sidebar)
        middle.addLayout(panes, 1)
        root = QVBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(bar)
        root.addLayout(middle, 1)
        self._spacings = [(box, box.spacing(), box.contentsMargins()) for box in (now, status)]
        return root

    def showEvent(self, event):
        super().showEvent(event)
        self.centralWidget().setFocus()  # rather than the first button, so that the keys work

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self):
        """Grow the song and the graphs to fill the window. The controls stay the size of other programs'."""
        width, height = self.DESIGN
        self.setMinimumSize(width, height)
        scale = min(self.width() / width, self.height() / height)
        scale = max(1.0, int(scale * 100) / 100)
        if scale == self._scale:
            return
        self._scale = self.playing.scale = scale
        for widget in (self.art, self.stereo_lamp, self.rds_lamp, self.rec_lamp, self.meter, self.dial, self.scope_view):
            widget.set_scale(scale)
        for box, spacing, m in self._spacings:
            box.setSpacing(round(spacing * scale))
            box.setContentsMargins(*(round(side * scale) for side in (m.left(), m.top(), m.right(), m.bottom())))
        self.playing.update()

    def _shortcuts(self):
        keys = {
            "Left": lambda: self.step(-1), "Right": lambda: self.step(1),
            "Shift+Left": lambda: self.seek(-1), "Shift+Right": lambda: self.seek(1),
            "Up": lambda: self.volume.setValue(self.volume.value() + 5),
            "Down": lambda: self.volume.setValue(self.volume.value() - 5),
            "M": self.toggle_mute, "F": lambda: self.frequency.edit(), "R": self.toggle_record, "Ctrl+Q": self.close,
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
            self.centralWidget().setFocus()  # or it would pass to the next button: the power switch
            self.scan_button.setEnabled(False)
            self.scan_button.setText("Scanning 0%")
            self.radio.scan()

    def toggle_mute(self):
        self._muted = not self._muted
        self._show_mute()
        self.radio.set_volume(self.config.volume, self._muted)

    def _show_mute(self):
        self.mute_button.setIcon(icon("muted" if self._muted else "volume", self.theme))
        self.mute_button.setToolTip("Unmute (M)" if self._muted else "Mute (M)")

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
        while self._ask_settings() == Settings.REDRESS:
            self._redress()
        self.centralWidget().setFocus()  # so that the number keys pick presets

    def _ask_settings(self):
        dialog = Settings(self, self.config, self._gains)
        result = dialog.exec()
        self.config.colour = dialog.colour.currentData()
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
        return result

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
            self._show_presets()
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
        name = self._station_name()
        if name and self._heard.get(self.config.frequency) != name:
            self._heard[self.config.frequency] = name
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
        self._show_art(art)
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
        self._show_art(art)
        self._refresh()

    def _expire_song(self):
        key = (self._info.text, self._info.title, self._info.artist)
        if self._known.get(key, (None,))[0]:
            self._song_seen = time.monotonic()  # still on air
        elif self._song and not self._by_ear and time.monotonic() - self._song_seen > self.SONG_LIFETIME:
            self._song = None
            self._show_art(None)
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
        self._show_art(None)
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

    def _show_art(self, art):
        self._art = art
        self.art.show_image(art)

    def _show_words(self, station, title, artist="", album=""):
        for widget, words in ((self.station, station), (self.title, title), (self.artist, artist), (self.album, album)):
            widget.setText(words)

    def _show_frequency(self, hz):
        self.frequency.setText(mhz(hz))
        self.dial.frequency = hz
        self.dial.update()
        self.scope_view.frequency = hz
        self.scope_view.update()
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
            self.preset_grid.addWidget(chip, i, 0)
            self._chips[key] = chip
        others = self._list_stations(keys)
        self.hint.setVisible(not keys and not others)
        self._rescale()
        self.dial.presets = [int(key) for key in keys]
        self.dial.update()
        self._show_save_button()

    def _list_stations(self, presets):
        """After the presets, the other stations the last scan found."""
        others = [hz for hz in self.config.stations if str(hz) not in presets]
        row = len(presets)
        if others and presets:
            heading = QLabel("Also found")
            heading.setObjectName("heading")
            self.preset_grid.addWidget(heading, row, 0)
            row += 1
        for hz in others:
            chip = QPushButton(f"{mhz(hz)}   {self._heard.get(hz, '')}".strip().replace("&", "&&"))
            chip.setCheckable(True)
            chip.setChecked(hz == self.dial.frequency)
            chip.clicked.connect(lambda _checked, hz=hz: self._tune_found(hz))
            self.preset_grid.addWidget(chip, row, 0)
            self._chips[str(hz)] = chip
            row += 1
        self.dial.names = {**self._heard, **{int(key): name for key, name in self.config.presets.items() if name}}
        return len(others)

    def _tune_found(self, hz):
        self.tune(hz)
        self._show_frequency(hz)  # tick its row again if it was already the current one

    def _apply_region(self):
        self.dial.region = REGIONS[self.config.region]
        self.scope_view.region = self.dial.region
        self.dial.stations = self.config.stations
        self.dial.update()
