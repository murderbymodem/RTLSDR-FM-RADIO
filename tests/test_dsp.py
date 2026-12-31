import numpy as np
import pytest

from fmradio.dsp import AUDIO_RATE, IQ_RATE, MPX_RATE, FmReceiver
from fmradio.rds import RdsDecoder, RdsDemodulator
from fmradio.sim import BAND, SimulatedDongle, multiplex


def broadcast(mpx, offset=280_000, noise=0.0):
    """Frequency-modulate a multiplex signal, as the dongle would deliver it."""
    n = np.arange(len(mpx) * 5)
    fine = np.fft.irfft(np.fft.rfft(mpx), len(n)) * 5  # exact, unlike linear interpolation
    iq = 0.4 * np.exp(1j * (2 * np.pi * 75_000 / IQ_RATE * np.cumsum(fine) + 2 * np.pi * offset / IQ_RATE * n))
    rng = np.random.default_rng(0)
    iq += noise * (rng.normal(size=len(n)) + 1j * rng.normal(size=len(n)))
    return np.clip(iq.astype(np.complex64).view(np.float32) * 128 + 127.5, 0, 255).astype(np.uint8).tobytes()


def receive(raw, deemphasis=75e-6):
    rx = FmReceiver(280_000, deemphasis)
    blocks = [rx.process(raw[i : i + 65_536]) for i in range(0, len(raw), 65_536)]
    return rx, np.concatenate([b[0] for b in blocks if b])


def tone_level(audio, hz):
    n = np.arange(len(audio))
    return 2 * abs(np.mean(audio * np.hanning(len(audio)) * 2 * np.exp(-2j * np.pi * hz / AUDIO_RATE * n)))


def tone(hz, seconds=1.0):
    return np.sin(2 * np.pi * hz / MPX_RATE * np.arange(int(MPX_RATE * seconds)))


def test_stereo_separation_and_distortion():
    rx, audio = receive(broadcast(multiplex(tone(1000, 2.5), tone(1700, 2.5))))
    audio = audio[-AUDIO_RATE:]  # once stereo has locked and faded in
    left, right = audio.T
    assert rx.stereo
    assert tone_level(left, 1000) > 0.6
    assert 20 * np.log10(tone_level(left, 1000) / tone_level(left, 1700)) > 30
    assert 20 * np.log10(tone_level(right, 1700) / tone_level(right, 1000)) > 30
    assert 20 * np.log10(tone_level(left, 1000) / tone_level(left, 2000)) > 40


@pytest.mark.parametrize("tau", [50e-6, 75e-6])
def test_deemphasis_curve(tau):
    def level(hz):
        return tone_level(receive(broadcast(multiplex(tone(hz, 0.5), tone(hz, 0.5))), tau)[1][8000:, 0], hz)

    for hz in (5_000, 10_000):
        measured = 20 * np.log10(level(hz) / level(400))
        ideal = -10 * np.log10((1 + (2 * np.pi * hz * tau) ** 2) / (1 + (2 * np.pi * 400 * tau) ** 2))
        assert measured == pytest.approx(ideal, abs=0.7)


def test_mono_station_stays_mono():
    rx, audio = receive(broadcast(multiplex(tone(1000), tone(1000), pilot=0)))
    assert not rx.stereo
    assert np.allclose(audio[:, 0], audio[:, 1], atol=1e-3)


def test_static_is_not_stereo_and_reads_as_no_signal():
    raw = np.random.default_rng(0).normal(127.5, 20, IQ_RATE).clip(0, 255).astype(np.uint8).tobytes()
    rx, _ = receive(raw)
    assert not rx.stereo and rx.quality < 8


def test_chunk_size_does_not_change_the_audio():
    raw = broadcast(multiplex(tone(1000, 0.2), tone(1700, 0.2)))
    whole = FmReceiver(280_000, 75e-6)
    a = np.concatenate([o[0] for i in range(0, len(raw), 11_400) if (o := whole.process(raw[i : i + 11_400]))])
    odd = FmReceiver(280_000, 75e-6)
    b = np.concatenate([o[0] for i in range(0, len(raw), 7_002) if (o := odd.process(raw[i : i + 7_002]))])
    n = min(len(a), len(b))
    assert n > 8000 and np.allclose(a[:n], b[:n], atol=1e-4)


@pytest.mark.parametrize("station", BAND, ids=lambda s: s.name)
def test_station_metadata_end_to_end(station):
    dongle = SimulatedDongle(IQ_RATE)
    dongle.tune(station.hz - 280_000)
    rx, demod, decoder = FmReceiver(280_000, 75e-6), RdsDemodulator(), RdsDecoder()
    count = 32_768
    for i in range(int(6 * IQ_RATE / count)):
        out = rx.process(dongle.samples(i * count, count))
        decoder.push(demod(out[1]))
    info = decoder.info
    assert (info.pi, info.name, info.pty) == (station.pi, station.name, station.pty)
    assert (info.title, info.artist) == station.songs[0]
    assert rx.stereo
