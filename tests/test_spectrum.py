import numpy as np
import pytest

from fmradio.audio import RATE
from fmradio.record import History
from fmradio.spectrum import BANDS, HIGH, LOW, WINDOW, levels


def tone(hz, amplitude=0.3):
    wave = amplitude * np.sin(2 * np.pi * hz * np.arange(WINDOW) / RATE)
    return np.column_stack([wave, wave]).astype(np.float32)


@pytest.mark.parametrize("hz", [60, 440, 3000, 12_000])
def test_a_tone_lights_its_own_band(hz):
    bars = levels(tone(hz))
    expected = np.log(hz / LOW) / np.log(HIGH / LOW) * BANDS
    assert abs(bars.argmax() + 0.5 - expected) <= 1.5
    far = np.abs(np.arange(BANDS) - expected) > 8
    assert bars[far].max() < 0.1


def test_silence_is_dark():
    assert not levels(np.zeros((WINDOW, 2), np.float32)).any()


def test_history_before():
    history = History()
    assert history.before(0, 10) is None
    for i in range(5):
        history.append(np.full((100, 2), i / 10, np.float32))
    got = history.before(150, 100)[:, 0] / 0.85
    assert len(got) == 100 and got[:50] == pytest.approx(0.2, abs=1e-3) and got[50:] == pytest.approx(0.3, abs=1e-3)
