import threading
import time

import numpy as np
import pytest

from fmradio.audio import RATE, Player
from fmradio.config import Config
from fmradio.radio import Radio
from fmradio.record import Take, write_mp3
from fmradio.rtlsdr import DeviceError
from fmradio.sim import BAND, SimulatedDongle
from fmradio.songs import Song

STATIONS = [s.hz for s in BAND]


class SilentPlayer:
    def __init__(self, on_error):
        self.on_error, self.blocks, self.closed = on_error, [], False

    def play(self, block):
        self.blocks.append(block)

    def close(self):
        self.closed = True


class Harness:
    def __init__(self, device=SimulatedDongle, **config):
        self.events, self.changed = [], threading.Condition()
        self.player = None
        self.radio = Radio(Config(**config), self.record, device, self.make_player)
        self.radio.start()

    def make_player(self, on_error):
        self.player = SilentPlayer(on_error)
        return self.player

    def record(self, name, value):
        with self.changed:
            self.events.append((name, value))
            self.changed.notify_all()

    def wait(self, name, test=lambda v: True, seconds=20):
        def found():
            return next(((v,) for n, v in self.events if n == name and test(v)), None)

        with self.changed:
            assert self.changed.wait_for(found, seconds), f"no {name} in {self.events[-5:]}"
            return found()[0]


@pytest.fixture
def start():
    running = []

    def go(*args, **kwargs):
        running.append(Harness(*args, **kwargs))
        return running[-1]

    yield go
    for h in running:
        h.radio.stop()
        assert h.radio._thread is None and h.player.closed


def test_plays_and_reports_the_song(start):
    h = start(region="americas", frequency=98_100_000)
    assert h.wait("rds", lambda i: i.title and i.name).title == "Dreams"
    assert h.wait("status", lambda s: s.stereo and s.rds).quality > 13
    assert 0.1 < max(abs(b).max() for b in h.player.blocks) <= 1.2
    seconds = sum(map(len, h.player.blocks)) / 48_000
    assert seconds > 1 and np.isfinite(h.player.blocks[-1]).all()


@pytest.mark.parametrize("region", ["americas", "world"])
def test_scan_finds_exactly_the_stations(start, region):
    h = start(region=region, frequency=98_100_000)
    h.radio.scan()
    assert h.wait("stations") == STATIONS


@pytest.mark.parametrize(
    "at, direction, expected",
    [(98_100_000, 1, 103_500_000), (98_100_000, -1, 94_900_000), (103_500_000, 1, 88_500_000), (97_900_000, 1, 98_100_000)],
)
def test_seek(start, at, direction, expected):
    h = start(region="americas", frequency=at)
    h.wait("opened")
    h.radio.seek(direction)
    h.wait("tuned", lambda hz: hz == expected)


def test_seek_on_an_empty_band_says_so(start):
    h = start(lambda rate: SimulatedDongle(rate, band=()), region="americas", frequency=98_100_000)
    h.radio.seek(1)
    assert "No other stations" in h.wait("notice")


def test_retune_drops_the_old_station(start):
    h = start(region="americas", frequency=98_100_000)
    h.wait("rds", lambda i: i.title == "Dreams")
    h.events.clear()
    h.radio.tune(94_900_000)
    h.wait("tuned")
    assert h.wait("rds", lambda i: i.title).title == "Get Lucky"
    assert all(v.pi in (None, BAND[1].pi) for n, v in h.events if n == "rds")


def test_history_covers_only_this_station(start):
    h = start(region="americas", frequency=98_100_000)
    deadline = time.monotonic() + 10
    while (latest := h.radio.history.latest(1)) is None:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert latest[1].shape == (48_000, 2) and 0.05 < abs(latest[1]).max() <= 1
    before = h.radio.history
    h.events.clear()
    h.radio.tune(94_900_000)
    h.wait("tuned")
    assert h.radio.history is not before and h.radio.history.position < 48_000


def test_missing_dongle(start):
    def absent(rate):
        raise DeviceError("No RTL-SDR dongle found.")

    assert "No RTL-SDR" in start(absent, frequency=98_100_000).wait("failed")


def test_unplugged_while_playing(start):
    class Unplugged(SimulatedDongle):
        def stream(self, callback, chunk_bytes):
            callback(self.samples(0, chunk_bytes // 2))
            time.sleep(0.2)

    assert "Replug" in start(Unplugged, frequency=98_100_000).wait("failed")


def test_lost_audio_output(start):
    h = start(frequency=98_100_000)
    h.wait("opened")
    h.player.on_error("Sound output stopped.")
    assert h.wait("failed") == "Sound output stopped."


def tripping(*bad_tunes):
    """A dongle whose given tuning commands fail (counted across reconnections), as a real one's did."""
    count = [0]

    class Tripping(SimulatedDongle):
        opened = 0

        def __init__(self, rate):
            super().__init__(rate)
            Tripping.opened += 1

        def tune(self, hz):
            count[0] += 1
            if count[0] in bad_tunes:
                raise DeviceError("The dongle stopped responding (couldn't tune).")
            super().tune(hz)

    return Tripping


def test_scan_survives_the_dongle_tripping(start, monkeypatch):
    monkeypatch.setattr(Radio, "RECONNECT_DELAY", 0.05)
    device = tripping(5, 20)
    h = start(device, region="americas", frequency=98_100_000)
    h.radio.scan()
    assert h.wait("stations") == STATIONS
    assert device.opened == 3
    steps = [v for n, v in h.events if n == "scanning"]
    assert steps == sorted(steps)  # carried on, rather than starting over
    h.wait("rds", lambda i: i.title == "Dreams")
    assert not [v for n, v in h.events if n == "failed"]


def test_seek_survives_the_dongle_tripping(start, monkeypatch):
    monkeypatch.setattr(Radio, "RECONNECT_DELAY", 0.05)
    h = start(tripping(4), region="americas", frequency=98_100_000)
    h.wait("opened")
    h.radio.seek(1)
    h.wait("tuned", lambda hz: hz == 103_500_000)


def test_dongle_that_keeps_tripping_is_reported(start, monkeypatch):
    monkeypatch.setattr(Radio, "RECONNECT_DELAY", 0.01)
    h = start(tripping(*range(2, 100)), region="americas", frequency=98_100_000)
    h.radio.scan()
    assert "couldn't tune" in h.wait("failed")


class Speakers:
    """Stands in for the sound card, and remembers the loudest sample."""

    loudest = 0.0

    def write(self, data):
        self.loudest = max(self.loudest, float(np.abs(np.frombuffer(data, "<f4")).max()))

    def close(self):
        pass


def test_recordings_ignore_volume_and_mute(tmp_path):
    heard, files = [], []
    for volume, muted in ((1.0, False), (0.1, False), (1.0, True), (0.0, False)):
        speakers = Speakers()
        config = Config(region="americas", frequency=98_100_000)
        radio = Radio(config, lambda *event: None, SimulatedDongle, lambda error: Player(error, lambda: speakers))
        radio.set_volume(volume, muted)
        radio.start()
        try:
            deadline = time.monotonic() + 20
            while radio.history.position < 3 * RATE:
                assert time.monotonic() < deadline
                time.sleep(0.02)
            take = Take(Song("A", "B"), None, "", radio.history, RATE, 3 * RATE, False)
            files.append(write_mp3(take, tmp_path).read_bytes())
        finally:
            radio.stop()
        heard.append(speakers.loudest)
    assert heard[0] > 0.1 and 0 < heard[1] < 0.01 and heard[2] == heard[3] == 0
    assert files[1] == files[2] == files[3] == files[0]
