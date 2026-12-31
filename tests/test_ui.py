import re
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QApplication

from fmradio import shazam, songs
from fmradio.audio import RATE
from fmradio.config import Config
from fmradio.rds import RdsInfo
from fmradio.record import History
from fmradio.scope import WIDTH, Scope
from fmradio.shazam import Heard
from fmradio.songs import Song
from fmradio.themes import theme_for
from fmradio.ui import Settings, Window


class StubRadio:
    def __init__(self, config, on_event):
        self.emit, self.calls, self.history, self.scope = on_event, [], History(), Scope()

    def play(self, seconds):
        for _ in range(seconds):
            self.history.append(np.full((RATE, 2), 0.1, np.float32))

    def __getattr__(self, name):
        return lambda *args: self.calls.append((name, *args))


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    w = Window(Config(region="americas", frequency=98_100_000), StubRadio)
    w._lookup_timer.setInterval(10)
    w.show()
    app.processEvents()
    yield w
    w.close()


def wait(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        # Not QTest.qWait, which holds Python's lock and starves background threads.
        loop = QEventLoop()
        QTimer.singleShot(10, loop.quit)
        loop.exec()


INFO = RdsInfo(pi=0x54A8, name="ROCK 98", pty=5, text="Get Lucky by Daft Punk", title="Get Lucky", artist="Daft Punk")


def test_song_appears_then_survives_a_slogan_and_clears_on_retune(window, monkeypatch):
    song = Song("Get Lucky", "Daft Punk", "RAM")
    monkeypatch.setattr(songs, "identify", lambda text, *a, **k: song if "Lucky" in text else None)
    window.radio.emit("rds", INFO)
    wait(lambda: window.artist.text() == "Daft Punk")
    assert window.title.text() == "Get Lucky" and window.station.text() == "WAAA  ·  Rock"
    window.radio.emit("rds", RdsInfo(pi=0x54A8, name="ROCK 98", pty=5, text="All rock - all day"))
    wait(lambda: any(k[0].startswith("All rock") for k in window._known))
    assert window.title.text() == "Get Lucky" and window.text.text() == ""
    window.step(1)
    assert window.title.text() == "98.3 FM" and window.artist.text() == ""


def test_result_for_a_previous_station_is_ignored(window, monkeypatch):
    def slow(*a, **k):
        time.sleep(0.2)
        return Song("Get Lucky", "Daft Punk")

    monkeypatch.setattr(songs, "identify", slow)
    window.radio.emit("rds", INFO)
    wait(lambda: window._pending)
    window.step(1)
    wait(lambda: window._known)
    assert window.title.text() == "98.3 FM"


def test_dial_click_tunes_to_a_channel(window):
    QTest.mouseClick(window.dial, Qt.MouseButton.LeftButton, pos=QPoint(window.dial.width() // 2, 50))
    hz = window.config.frequency
    assert ("tune", hz) in window.radio.calls
    assert (hz - 87_900_000) % 200_000 == 0 and abs(hz - 97_900_000) < 200_000


def test_presets_save_recall_and_remove(window):
    window.radio.emit("rds", INFO)
    QTest.mouseClick(window.save_button, Qt.MouseButton.LeftButton)
    assert Config.load().presets == {"98100000": "WAAA"}
    window.step(1)
    QTest.keyClick(window, Qt.Key.Key_1)
    assert window.config.frequency == 98_100_000
    QTest.mouseClick(window.save_button, Qt.MouseButton.LeftButton)
    assert Config.load().presets == {}


def test_step_wraps_at_band_edge(window):
    window.tune(107_900_000)
    window.step(1)
    assert window.config.frequency == 87_900_000


def test_failure_explains_and_offers_retry(window):
    window.radio.emit("failed", "No RTL-SDR dongle found.")
    assert window.artist.text() == "No RTL-SDR dongle found." and window.retry.isVisible()
    QTest.mouseClick(window.retry, Qt.MouseButton.LeftButton)
    assert window.radio.calls[-1] == ("start",) and window.retry.isHidden()


def test_status_and_scan_progress(window):
    window.radio.emit("status", SimpleNamespace(quality=22, stereo=True, rds=True))
    assert window.stereo_lamp.lit and window.rds_lamp.lit
    window.radio.emit("status", SimpleNamespace(quality=6, stereo=False, rds=False))
    assert not window.stereo_lamp.lit
    window.scan()
    window.radio.emit("scanning", 0.5)
    assert window.scan_button.text() == "Scanning 50%" and not window.scan_button.isEnabled()
    window.radio.emit("stations", [98_100_000])
    window.radio.emit("scanning", 1.0)
    assert window.scan_button.isEnabled() and Config.load().stations == [98_100_000]


def press(widget, keys):
    for key in keys:
        QTest.keyClick(widget, key)


@pytest.mark.parametrize(
    "keys, hz",
    [("1035", 103_500_000), ("981", 98_100_000), ("94.9", 94_900_000), ("99\r", 99_100_000), ("101\r", 101_100_000)],
)
def test_typing_a_frequency_tunes(window, keys, hz):
    window.tune(90_100_000)
    QTest.mouseClick(window.frequency, Qt.MouseButton.LeftButton)
    for key in keys:
        QTest.keyClick(window.frequency, Qt.Key.Key_Return) if key == "\r" else QTest.keyClick(window.frequency, key)
    assert window.config.frequency == hz and window.radio.calls[-1] == ("tune", hz)
    assert not window.frequency.hasFocus()


def test_typing_digits_does_not_trigger_presets(window):
    window.config.presets = {"90100000": "A", "91100000": "B"}
    QTest.keyClick(window, Qt.Key.Key_F)
    press(window.frequency, "10")
    assert window.config.frequency == 98_100_000
    QTest.keyClick(window.frequency, Qt.Key.Key_Backspace)
    QTest.keyClick(window.frequency, Qt.Key.Key_Escape)
    assert window.frequency.text() == "98.1" and window.frequency._cells() == " 981"
    QTest.keyClick(window, Qt.Key.Key_1)
    assert window.config.frequency == 90_100_000


@pytest.mark.parametrize("keys", ["700", "1999"])
def test_typing_outside_the_band_explains(window, keys):
    QTest.mouseClick(window.frequency, Qt.MouseButton.LeftButton)
    press(window.frequency, keys)
    assert window.text.text() == "Enter a frequency from 87.9 to 107.9."
    assert window.config.frequency == 98_100_000 and window.frequency._cells() == " 981"


@pytest.fixture
def ear(window, monkeypatch):
    heard = []
    answers = SimpleNamespace(song=Song("Halo", "Beyoncé"), heard=heard, offset=5)

    def recognise(audio):
        heard.append(audio)
        return answers.song and Heard(answers.song, answers.offset)

    monkeypatch.setattr(shazam, "recognise", recognise)
    window.radio.play(15)
    window.config.shazam = True
    window.radio.emit("status", SimpleNamespace(quality=22, stereo=True, rds=False))

    def listen():
        window._listen_at = 0
        window._listen()
        wait(lambda: not window._listening)

    answers.listen = listen
    return answers


def test_shazam_names_the_song_and_forgets_it_after_two_misses(window, ear):
    ear.listen()
    assert (window.title.text(), window.text.text()) == ("Halo", "Identified by Shazam")
    ear.song = None
    ear.listen()
    assert window.title.text() == "Halo"
    ear.listen()
    assert window.title.text() == "98.1 FM"


def test_shazam_is_not_asked_without_need(window, ear, monkeypatch):
    window._listen()  # the station still has time to name the song itself
    window.config.shazam = False
    ear.listen()
    window.config.shazam = True
    window.radio.emit("status", SimpleNamespace(quality=6, stereo=False, rds=False))
    ear.listen()  # only static
    window.radio.emit("status", SimpleNamespace(quality=22, stereo=True, rds=True))
    monkeypatch.setattr(songs, "identify", lambda *a, **k: Song("Get Lucky", "Daft Punk"))
    window.radio.emit("rds", INFO)
    wait(lambda: window._song)
    ear.listen()  # RDS has it
    assert ear.heard == []


def test_shazam_answer_for_a_previous_station_is_ignored(window, ear):
    window._listen_at = 0
    window._listen()
    window.step(1)
    wait(lambda: not window._listening)
    assert window.title.text() == "98.3 FM"


def test_shazam_is_off_by_default():
    assert Config().shazam is False


def test_number_keys_select_presets_from_the_start(window):
    assert not window.frequency.hasFocus()


def test_shazam_setting_can_be_ticked_when_installed_and_explains_when_not(window, monkeypatch):

    monkeypatch.setattr(shazam, "available", lambda: True)
    box = Settings(window, window.config, []).shazam
    box.click()
    assert box.isEnabled() and box.isChecked()
    monkeypatch.setattr(shazam, "available", lambda: False)
    assert not Settings(window, window.config, []).shazam.isEnabled()


LONG = Song(
    "It's the End of the World as We Know It (And I Feel Fine) and Several More Words Besides",
    "Crosby, Stills, Nash & Young with the Royal Philharmonic Orchestra",
    "The Complete Anniversary Collection, Volume Two: Deluxe Expanded Edition",
)


@pytest.mark.parametrize("size", [(970, 590), (1280, 780), (1920, 1080), (1000, 1080)])
@pytest.mark.parametrize("song", [Song("Halo", "Beyoncé", "I Am"), LONG, Song("Donaudampfschifffahrtsgesellschaft" * 2, "X")])
def test_song_text_always_fits(window, size, song):
    window.resize(*size)
    window._song = song
    window._refresh()
    QTest.qWait(20)
    placed, fits = window.playing.arrange()
    assert fits
    title = next(font for line, font, _ in placed if line is window.title)
    if song.title == "Halo":
        assert title.pixelSize() == round(38 * window._scale)


def test_everything_scales_to_a_1080p_window(window):
    window.resize(1920, 1080)
    QTest.qWait(20)
    assert window._scale == 1.83 and window.size().toTuple() == (1920, 1080)
    assert window.art.width() > 290
    QTest.mouseClick(window.dial, Qt.MouseButton.LeftButton, pos=QPoint(window.dial.width() // 2, 50))
    assert abs(window.config.frequency - 97_900_000) < 200_000


def test_scrolling_station_name_is_never_shown(window, monkeypatch):
    window._name_timer.setInterval(100)
    for fragment in ("NOW PLAY", "ING GET ", "LUCKY BY"):
        window.radio.emit("rds", RdsInfo(pi=0xC201, name=fragment, pty=5))
        assert window.title.text() == "98.1 FM"
        QTest.qWait(50)
    QTest.qWait(200)
    assert window.title.text() == "98.1 FM" and window.station.text() == "Rock"


def test_steady_station_name_is_shown(window):
    window._name_timer.setInterval(30)
    window.radio.emit("rds", RdsInfo(pi=0xC201, name="ROCK 98", pty=5))
    wait(lambda: window.title.text() == "ROCK 98")


def test_unconfirmed_song_must_last_to_replace_a_confirmed_one(window, monkeypatch):
    monkeypatch.setattr(Window, "UNSURE_FOR", 0.1)
    real = Song("Get Lucky", "Daft Punk", "RAM", "https://d/x.jpg")
    monkeypatch.setattr(songs, "fetch_art", lambda url: b"")
    monkeypatch.setattr(songs, "identify", lambda text, t, a: real if t == "Get Lucky" else Song(t, a))
    window.radio.emit("rds", INFO)
    wait(lambda: window._song)
    advert = RdsInfo(pi=0x54A8, text="advert", title="Big Sale", artist="Car World")
    window.radio.emit("rds", advert)
    wait(lambda: len(window._known) == 2)
    assert window.title.text() == "Get Lucky"
    wait(lambda: window.title.text() == "Big Sale")


def test_window_size_is_remembered(window):
    window.resize(1400, 900)
    window.close()
    again = Window(Config.load(), StubRadio)
    assert again.size().toTuple() == (1400, 900)
    again.close()



@pytest.mark.parametrize("size", [(970, 640), (1920, 1080)])
def test_ten_presets_fit_on_screen(window, size):
    window.resize(*size)
    window.config.presets = {str(hz): "WAAA" for hz in range(88_100_000, 98_000_000, 1_000_000)}
    window._show_presets()
    QTest.qWait(50)
    assert window.size().toTuple() == size
    assert max(chip.geometry().bottom() for chip in window._chips.values()) < size[1] - 20


def saved(tmp_path):
    rec = tmp_path / "rec"
    return sorted(str(p.relative_to(rec)) for p in rec.rglob("*.mp3"))


def test_records_songs_named_by_the_station(window, tmp_path, monkeypatch):
    window.config.recordings = str(tmp_path / "rec")
    monkeypatch.setattr(songs, "identify", lambda text, *a, **k: Song(text[7:], "Band") if "Band" in text else None)
    window.radio.emit("tuned", 98_100_000)

    def station_says(text):
        window.radio.emit("rds", RdsInfo(pi=0x54A8, text=text))
        wait(lambda: window._info.text == text and not window._lookup_timer.isActive())
        wait(lambda: "Band" not in text or window.title.text() == text[7:])
        window.radio.play(60)

    station_says("Band - Song One")
    station_says("Band - Song Two")
    window.toggle_record()  # partway through: the start is still remembered
    assert window.rec_lamp.lit and window.record_button.isChecked()
    station_says("Slogan")
    station_says("Band - Song Two")
    station_says("Band - Song Three")
    window.recorder.tick()
    wait(lambda: saved(tmp_path) == ["98.1 WAAA/Band - Song Two.mp3"])
    wait(lambda: window.text.text() == "Saved Band - Song Two.mp3")
    # 180 s on air plus 5 s either side, at 192 kbit/s
    assert (tmp_path / "rec" / "98.1 WAAA" / "Band - Song Two.mp3").stat().st_size == pytest.approx(190 * 24_000, rel=0.01)
    window.step(1)
    wait(lambda: "partial/98.1 WAAA/Band - Song Three (partial).mp3" in saved(tmp_path))


def test_shazam_places_the_start_of_a_recording(window, ear, tmp_path):
    window.config.recordings = str(tmp_path / "rec")
    window.radio.emit("tuned", 98_100_000)
    window.radio.emit("status", SimpleNamespace(quality=22, stereo=True, rds=False))
    window.toggle_record()
    window.radio.play(65)
    ear.offset = 40  # at 73 s, so it began at 33 s
    window.radio.play(5)
    ear.listen()
    window.radio.play(60)
    ear.song, ear.offset = Song("Next", "Band"), 10  # at 133 s, so 123 s
    ear.listen()
    window.radio.play(10)
    window.recorder.tick()
    wait(lambda: saved(tmp_path) == ["98.1 FM/Beyoncé - Halo.mp3"])
    assert (tmp_path / "rec" / "98.1 FM" / "Beyoncé - Halo.mp3").stat().st_size == pytest.approx(96 * 24_000, rel=0.01)


def test_unreachable_folder_falls_back_to_the_default(window, tmp_path, monkeypatch):
    def unreachable(url):
        raise OSError("can't connect to the network folder")

    monkeypatch.setattr("fmradio.places._mount", unreachable)
    monkeypatch.setattr("fmradio.ui.default_recordings_folder", lambda: str(tmp_path / "rec"))
    window.config.recordings = "smb://nas/music"
    window.radio.emit("tuned", 98_100_000)
    window.toggle_record()
    window.radio.play(30)
    window.recorder.heard(Song("A", "B"), None, "x")
    window.toggle_record()
    wait(lambda: "instead" in window.text.text())
    assert saved(tmp_path) == ["partial/98.1 FM/B - A (partial).mp3"]


def test_settings_checks_the_recordings_folder(window, tmp_path):
    dialog = Settings(window, window.config, [])
    dialog.show()
    before = dialog.folder
    dialog._set_folder("not a folder")
    assert dialog.folder == before and "smb://" in dialog._folder_state.text()
    dialog._set_folder(str(tmp_path / "new"))
    wait(lambda: dialog._folder_state.text() == "Recordings will be saved here.")
    assert dialog.folder == str(tmp_path / "new") and saved(tmp_path / "new") == []
    (tmp_path / "file").write_text("")
    dialog._set_folder(str(tmp_path / "file"))
    wait(lambda: "Can't save here" in dialog._folder_state.text())
    QTest.qWait(20)
    for label in dialog.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    dialog.close()


def test_unwritable_folder_is_explained(window, tmp_path, monkeypatch):
    monkeypatch.setattr("fmradio.ui.default_recordings_folder", lambda: str(tmp_path / "rec"))
    (tmp_path / "rec").write_text("a file, not a folder")
    window.config.recordings = str(tmp_path / "rec")
    window.radio.emit("tuned", 98_100_000)
    window.toggle_record()
    window.radio.play(30)
    window.recorder.heard(Song("A", "B"), None, "x")
    window.toggle_record()
    wait(lambda: window.text.text().startswith("Couldn't save the recording"))


def test_closing_the_window_saves_the_song_in_progress(window, tmp_path):
    window.config.recordings = str(tmp_path / "rec")
    window.radio.emit("tuned", 98_100_000)
    window.toggle_record()
    window.radio.play(30)
    window.recorder.heard(Song("A", "B"), None, "x")
    window.close()
    assert saved(tmp_path) == ["partial/98.1 FM/B - A (partial).mp3"]



def test_launcher(tmp_path, monkeypatch):
    from fmradio import launcher

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["/opt/my radio/100%/fmradio"])
    entry = launcher.install()
    assert entry == tmp_path / "applications/fmradio.desktop"
    assert 'Exec="/opt/my radio/100%%/fmradio"\n' in entry.read_text()
    assert (tmp_path / "icons/hicolor/scalable/apps/fmradio-icon-3daee9.svg").read_bytes().startswith(b"<svg")


def test_doubtful_call_letters_need_confirming(window):
    window.config.presets = {"104500000": "KAUL"}
    window.radio.emit("tuned", 104_500_000)
    window.radio.emit("rds", RdsInfo(pi=0x1213, pty=5, text="Philadelphia's Alternative"))
    assert "KAUL" not in window.station.text() + window.title.text()
    assert window.title.text() == "104.5 FM" and window.text.text() == "Philadelphia's Alternative"
    assert window.config.presets == {"104500000": ""}
    window.radio.emit("tuned", 90_300_000)
    window.radio.emit("rds", RdsInfo(pi=0x1CF5, text="You're listening to KEXP"))
    assert window.title.text() == "KEXP"


def test_text_keeps_clear_of_the_lamps(window):
    window.radio.emit("tuned", 98_100_000)
    window._show_words("A very long station name " * 4, "Title " * 12, "Artist")
    QTest.qWait(20)
    placed, fits = window.playing.arrange()
    assert fits
    lamps = window.corner.geometry()
    for _line, _font, rect in placed:
        assert rect.top() >= lamps.height() or rect.right() <= lamps.left() - window.playing.x()



def test_launcher_follows_the_appimage(tmp_path, monkeypatch):
    from fmradio import launcher

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("APPDIR", str(Path(launcher.__file__).parents[1]))
    old, new = tmp_path / "old.AppImage", tmp_path / "new.AppImage"
    old.touch()
    monkeypatch.setenv("APPIMAGE", str(old))
    launcher.repair()
    entry = tmp_path / "share/applications/fmradio.desktop"
    assert not entry.exists()  # only ever added on request
    launcher.install()
    monkeypatch.setenv("APPIMAGE", str(new))
    launcher.repair()
    assert f'Exec="{old}"' in entry.read_text()  # both exist, and are the same version: leave it alone
    old.unlink()
    launcher.repair()
    assert f'Exec="{new}"' in entry.read_text()
    monkeypatch.setenv("APPDIR", "/tmp/.mount_other")  # started from some other program's AppImage
    launcher.install()
    assert "AppImage" not in entry.read_text()


def test_settings_adds_the_launcher(window, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    dialog = Settings(window, window.config, [])
    dialog._menu_button.click()
    assert dialog._menu_button.text() == "Added"
    assert (tmp_path / "share/applications/fmradio.desktop").exists()


def test_settings_opens_with_all_its_text_and_fits_a_1080p_screen(window):
    window.resize(1920, 1080)
    QTest.qWait(20)
    dialog = Settings(window, window.config, [0.0, 29.7])
    dialog.show()
    QTest.qWait(50)
    for label in dialog.findChildren(QLabel):
        if label.isVisible() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    assert dialog.height() < 1000
    dialog.close()


def test_station_name_is_shown_once(window):
    window._name_timer.setInterval(10)
    window.radio.emit("tuned", 98_100_000)
    window.radio.emit("rds", RdsInfo(pi=0xC201, name="SKY FM", pty=9))
    wait(lambda: window.title.text() == "SKY FM")
    assert window.station.text() == "Top 40"
    window._song = Song("Halo", "Beyoncé")
    window._refresh()
    assert window.station.text() == "SKY FM  ·  Top 40"


def test_a_song_cut_off_by_retuning_is_filed_under_the_station_it_came_from(window, tmp_path):
    window.config.recordings = str(tmp_path / "rec")
    window.radio.emit("tuned", 98_100_000)
    window.radio.emit("rds", RdsInfo(pi=0x54A8))
    window.toggle_record()
    window.radio.play(30)
    window.recorder.heard(Song("A", "B"), None, "x")
    window.radio.emit("tuned", 94_900_000)
    wait(lambda: saved(tmp_path) == ["partial/98.1 WAAA/B - A (partial).mp3"])
    wait(lambda: window.text.text() == "Saved in partial: B - A (partial).mp3")




def test_station_list_tunes_and_learns_names(window):
    window.radio.emit("stations", [88_500_000, 94_900_000, 98_100_000])
    window.toggle_preset()
    assert list(window._chips) == ["98100000", "88500000", "94900000"]  # presets first
    QTest.mouseClick(window._chips["94900000"], Qt.MouseButton.LeftButton)
    assert window.config.frequency == 94_900_000 and window._chips["94900000"].isChecked()
    window.radio.emit("rds", RdsInfo(pi=0x7A31, name="NEON", text="Neon"))
    window._names, window._info = {"NEON"}, RdsInfo(name="NEON")
    window._on_name_steady()
    assert window._chips["94900000"].text() == "94.9   NEON"


def test_clicking_a_signal_tunes_to_it(window):
    view, scope = window.scope_view, window.radio.scope
    centre = 98_100_000 - 280_000
    noise = np.random.default_rng(0).integers(120, 136, 65_536, np.uint8).tobytes()
    scope.observe(centre, noise)
    scope.observe(centre, noise)
    view.advance()
    x = round((97_700_000 - centre) / WIDTH * view.width() + view.width() / 2)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(x, 20))
    assert window.config.frequency == 97_700_000



def test_window_follows_the_desktops_colours(window, tmp_path):
    settings = tmp_path / "kdeglobals"
    settings.write_text("[Colors:Window]\nBackgroundNormal=239,240,241\n")
    window._redress()
    assert window.theme.window == "#eff0f1"
    settings.write_text("[Colors:Window]\nBackgroundNormal=32,35,38\n[Colors:Selection]\nBackgroundNormal=#e93d58\n")
    wait(lambda: window.theme.window == "#202326")
    assert window.theme.accent == "#e93d58"


def test_changing_colours_keeps_everything_going(window):
    window.radio.emit("rds", RdsInfo(pi=0x54A8, name="ROCK 98", pty=5))
    window.radio.emit("status", SimpleNamespace(quality=22, stereo=True, rds=True))
    window._song = Song("Halo", "Beyoncé", "I Am")
    window._refresh()
    window.toggle_record()
    window.toggle_preset()
    window.volume.setValue(35)
    window.toggle_mute()
    asked = len(window.radio.calls)
    for colour in ("dark", "light", "desktop"):
        window.config.colour = colour
        window._redress()
        QTest.qWait(20)
        assert window.theme == theme_for(Config(colour=colour)) and window.theme.dark == (colour == "dark")
        assert (window.title.text(), window.artist.text(), window.album.text()) == ("Halo", "Beyoncé", "I Am")
        assert window.stereo_lamp.lit and window.rds_lamp.lit and window.rec_lamp.isVisible()
        assert window.record_button.isChecked() and window.recorder.enabled and window.volume.value() == 35
        assert "Unmute" in window.mute_button.toolTip() and window.frequency.text() == "98.1"
        assert window._chips["98100000"].isChecked()
        assert window.focusWidget() is window.centralWidget()
    assert window.radio.calls[asked:] == []  # the radio itself never noticed


def test_picking_colours_in_settings_applies_them_and_returns_there(window):
    seen = []

    def use():
        dialog = QApplication.activeModalWidget()
        if dialog is None:
            return
        seen.append((window.theme.dark, dialog.colour.currentData()))
        if len(seen) == 1:
            dialog.colour.setCurrentIndex(dialog.colour.findData("dark"))
            dialog.colour.activated.emit(dialog.colour.currentIndex())
        else:
            dialog.reject()

    timer = QTimer(interval=100)
    timer.timeout.connect(use)
    timer.start()
    window.open_settings()
    timer.stop()
    assert seen == [(False, "desktop"), (True, "dark")] and Config.load().colour == "dark"
    assert window.focusWidget() is window.centralWidget()  # number keys pick presets, not digits


def test_settings_from_the_prototype_still_load(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "fmradio").mkdir()
    (tmp_path / "fmradio/config.json").write_text('{"look": "retro", "colour": "blue", "frequency": 94900000}')
    config = Config.load()
    assert config.frequency == 94_900_000 and theme_for(config) == theme_for(Config())


def test_scanning_does_not_leave_the_keyboard_on_the_power_button(window):
    window.scan_button.setFocus()
    window.scan()
    assert window.focusWidget() is window.centralWidget()


def test_opening_a_newer_appimage_takes_over_the_menu_entry(tmp_path, monkeypatch):
    from fmradio import launcher

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("APPDIR", str(Path(launcher.__file__).parents[1]))
    old, new = tmp_path / "old.AppImage", tmp_path / "new.AppImage"
    old.touch()
    new.touch()
    entry = tmp_path / "share/applications/fmradio.desktop"
    pictures = tmp_path / "share/icons/hicolor/scalable/apps"
    pictures.mkdir(parents=True)
    entry.parent.mkdir(parents=True)
    (pictures / "fmradio.svg").write_text("the old radio")
    entry.write_text(f'[Desktop Entry]\nExec="{old}"\nIcon=fmradio\n')  # as 0.11.0 wrote it
    monkeypatch.setenv("APPIMAGE", str(new))
    monkeypatch.setattr(launcher, "__version__", "0.12.0b3")
    launcher.repair()
    assert f'Exec="{new}"' in entry.read_text() and "Icon=fmradio-icon-3daee9\n" in entry.read_text()
    assert [p.name for p in pictures.iterdir()] == ["fmradio-icon-3daee9.svg"]
    monkeypatch.setenv("APPIMAGE", str(old))
    monkeypatch.setattr(launcher, "__version__", "0.12.0b2")
    launcher.repair()
    assert f'Exec="{new}"' in entry.read_text()  # an older one doesn't take it back
    monkeypatch.setattr(launcher, "__version__", "0.12.0")
    launcher.repair()
    assert f'Exec="{old}"' in entry.read_text()  # a release follows its betas


def test_the_icon_takes_the_desktops_accent_colour(window, tmp_path, monkeypatch):
    from fmradio import launcher, plasma

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    entry = launcher.install()
    before = entry.read_text()
    green = plasma.DARK | {"highlight": "#12a35b", "highlighted": "#141618"}
    monkeypatch.setattr(plasma, "scheme", lambda: green)
    launcher.repair()
    assert entry.read_text() == before.replace("icon-3daee9", "icon-12a35b")
    (picture,) = (tmp_path / "share/icons/hicolor/scalable/apps").iterdir()
    assert picture.name == "fmradio-icon-12a35b.svg" and '"#12a35b"' in picture.read_text()
    assert "#1b9b70" not in picture.read_text()
    assert "#fcfcfc" in picture.read_text()  # though selected text here is dark
    window._redress()
    shown = QApplication.windowIcon().pixmap(96, 96).toImage().pixelColor(12, 11)
    assert shown.green() > shown.blue() > shown.red() and abs(shown.green() - 0xA3) < 8
    monkeypatch.setattr(launcher, "__version__", "0.11.0")
    monkeypatch.setattr(plasma, "scheme", lambda: plasma.DARK)
    launcher.repair()
    assert "icon-12a35b" in entry.read_text()  # an older copy leaves a newer one's entry alone


def test_the_band_only_suggests_a_scan_before_the_first_one(window, monkeypatch):
    from PySide6.QtGui import QPainter

    said = []
    draw = QPainter.drawText
    monkeypatch.setattr(QPainter, "drawText", lambda self, *args: (said.append(args[-1]), draw(self, *args))[1])
    window.dial.stations = []
    window.dial.grab()
    assert "Scan to see the whole band" in said
    said.clear()
    window.dial.stations = [98_100_000]
    window.dial.grab()
    assert said and "Scan to see the whole band" not in said
