import numpy as np

from fmradio.dsp import IQ_RATE
from fmradio.scope import BAND_LOW, BAND_STEP, BINS, WIDTH, Scope, strengths
from fmradio.sim import SimulatedDongle


def tone(offset, count=32_768):
    rng = np.random.default_rng(1)
    noise = rng.normal(size=(count, 2)) * 3
    wave = np.exp(2j * np.pi * offset * np.arange(count) / IQ_RATE) * 40
    return np.clip(noise + np.column_stack((wave.real, wave.imag)) + 127.5, 0, 255).astype(np.uint8).tobytes()


def test_a_signal_appears_at_its_own_frequency():
    for offset in (-400_000, 130_000, 450_000):
        found = strengths(tone(offset))
        assert len(found) == BINS and found.max() > 30 and abs(np.median(found)) < 3
        assert abs((found.argmax() + 0.5) / BINS * WIDTH - WIDTH / 2 - offset) < 2_000


def test_the_dongles_own_spur_is_hidden():
    assert strengths(tone(0)).max() < 6


def test_band_view_builds_up_from_each_place_listened_to():
    scope, dongle = Scope(), SimulatedDongle(IQ_RATE)
    dongle.tune(98_000_000)
    raw = dongle.samples(0, 32_768)
    scope.survey(98_000_000, raw)
    assert np.isnan(scope.band).all()  # not measured unless a look shows it
    scope.wanted = True
    scope.survey(98_000_000, raw)
    at = lambda hz: (hz - BAND_LOW) // BAND_STEP
    assert np.nanargmax(scope.band) in range(at(98_000_000), at(98_200_000))
    assert np.isnan(scope.band[at(94_900_000)]) and not np.isnan(scope.band[at(97_600_000)])


def test_waterfall_lines_are_each_taken_once():
    scope = Scope()
    scope.wanted = True
    for _ in range(6):
        scope.observe(98_000_000, tone(100_000))
    assert [centre for centre, _ in scope.take_rows()] == [98_000_000] * 3
    assert scope.take_rows() == []
