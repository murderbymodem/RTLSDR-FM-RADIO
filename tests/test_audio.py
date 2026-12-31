import threading
import time

import numpy as np

from fmradio.audio import RATE, Player, stretch
from fmradio.config import Config


class FakeOutput:
    def __init__(self, fail=False):
        self.data, self.fail, self.closed = [], fail, False

    def write(self, data):
        if self.fail:
            raise OSError
        self.data.append(np.frombuffer(data, "<f4").reshape(-1, 2))

    def close(self):
        self.closed = True


def test_stretch_keeps_the_waveform():
    t = np.arange(1200) / RATE
    block = np.column_stack([np.sin(2 * np.pi * 440 * t)] * 2).astype(np.float32)
    for change in (1, -1):
        out = stretch(block, change)
        assert len(out) == 1200 + change
        assert abs(out[0, 0] - block[0, 0]) < 1e-6 and abs(out[-1, 0] - block[-1, 0]) < 1e-6


def test_plays_scaled_and_clipped_audio_then_closes():
    out = FakeOutput()
    player = Player(lambda m: None, backend=lambda: out)
    player.volume = 1.0
    for _ in range(3):
        player.play(np.full((1200, 2), 5, np.float32))
    player.close()
    assert out.data[-1].max() == 1.0
    assert out.closed and player.queued_seconds == 0


def test_reports_lost_output():
    failed = threading.Event()
    player = Player(lambda m: failed.set(), backend=lambda: FakeOutput(fail=True))
    player.play(np.zeros((1200, 2), np.float32))
    assert failed.wait(2)


def test_stalled_output_does_not_grow_without_bound():
    class Stalled(FakeOutput):
        def write(self, data):
            time.sleep(0.5)

    player = Player(lambda m: None, backend=Stalled)
    for _ in range(200):
        player.play(np.zeros((1200, 2), np.float32))
    assert player.queued_seconds < 0.7


def test_config_round_trip_and_bad_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert Config.load().presets == {}
    config = Config(region="world", frequency=101_100_000, presets={"101100000": "WXYZ"}, stations=[101_100_000])
    config.save()
    assert Config.load() == config
    (tmp_path / "fmradio" / "config.json").write_text("{broken")
    assert Config.load().presets == {}
