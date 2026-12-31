import numpy as np
import pytest

from fmradio import rds
from fmradio.rds import RdsDecoder, RdsDemodulator, call_sign, call_sign_is_certain, checkword
from fmradio.sim import bits_of, group_bits, name_groups, tag_groups, text_groups


def decode(groups):
    decoder = RdsDecoder()
    decoder.push(bits_of(groups))
    return decoder


TEXT = "Get Lucky by Daft Punk"
SONG = (
    name_groups(0x54A8, "ROCK 98") * 3
    + text_groups(0x54A8, TEXT)
    + tag_groups(0x54A8, TEXT, "Get Lucky", "Daft Punk")
)


def test_checkword_matches_the_generator_polynomial():
    # g(x) = x^10+x^8+x^7+x^5+x^4+x^3+1 divides every valid codeword.
    word = 0x1234 << 10 | checkword(0x1234)
    for bit in range(25, 9, -1):
        if word >> bit & 1:
            word ^= 0b10110111001 << (bit - 10)
    assert word == 0


def test_decodes_name_text_and_tags():
    info = decode(SONG).info
    assert (info.pi, info.name, info.pty, info.text) == (0x54A8, "ROCK 98", 5, TEXT)
    assert (info.title, info.artist) == ("Get Lucky", "Daft Punk")


def test_syncs_mid_stream():
    decoder = RdsDecoder()
    decoder.push(bits_of(SONG * 2)[37:])
    assert decoder.info.title == "Get Lucky"


def test_new_text_never_mixes_with_old_text_or_old_tags():
    decoder = decode(SONG)
    new = "Weather at the top of the hour"
    for g in text_groups(0x54A8, new, flag=1):
        decoder.push(group_bits(*g))
        assert decoder.info.text in (TEXT, new)
    assert decoder.info.text == new
    decoder.push(bits_of(tag_groups(0x54A8, new, "Weather", "hour", running=0)))
    assert (decoder.info.title, decoder.info.artist) == ("", "")


def test_text_change_without_flag_toggle():
    decoder = decode(SONG)
    decoder.push(bits_of(text_groups(0x54A8, "One More Time by Daft Punk")))
    assert decoder.info.text in (TEXT, "One More Time by Daft Punk")
    decoder.push(bits_of(text_groups(0x54A8, "One More Time by Daft Punk")))
    assert decoder.info.text == "One More Time by Daft Punk"


def test_noise_produces_nothing():
    decoder = RdsDecoder()
    decoder.push(np.random.default_rng(1).integers(0, 2, 60_000).tolist())
    assert decoder.info.name == "" and decoder.info.text == ""


def test_repairs_short_bursts():
    bits = bits_of(SONG * 2)
    for i in range(400, len(bits), 260):
        bits[i] ^= 1
        bits[i + 1] ^= 1
    decoder = RdsDecoder()
    decoder.push(bits)
    assert decoder.info.title == "Get Lucky"


@pytest.mark.parametrize(
    "pi, call", [(0x1000, "KAAA"), (0x54A7, "KZZZ"), (0x54A8, "WAAA"), (0x994F, "WZZZ"), (0xC201, None), (None, None)]
)
def test_call_signs(pi, call):
    assert call_sign(pi) == call


def modulate(bits, offset_hz=0.0, clock_ppm=0.0, snr_db=30.0, seed=0):
    """Differentially encoded biphase at 19 kHz, with receiver impairments."""
    level, symbols = 0, []
    for bit in bits:
        level ^= bit
        symbols.append(2 * level - 1)
    x = np.zeros(len(symbols) * rds.SPS)
    x[:: rds.SPS] = symbols
    x = np.convolve(x, rds.pulse(), "same")
    at = np.arange(0, len(x) - 1, 1 + clock_ppm * 1e-6)
    x = np.interp(at, np.arange(len(x)), x)
    rng = np.random.default_rng(seed)
    noise = (rng.normal(size=len(x)) + 1j * rng.normal(size=len(x))) * np.sqrt(0.5)
    power = 1 / rds.SPS  # unit-energy pulses
    n = np.arange(len(x))
    y = x * np.exp(2j * np.pi * offset_hz * n / 19_000 + 1j) + noise * np.sqrt(power * rds.SPS / 10 ** (snr_db / 10))
    return y.astype(np.complex64)


@pytest.mark.parametrize("offset, ppm, snr", [(0, 0, 30), (3, 40, 20), (-3, -40, 20), (1, 10, 11)])
def test_demodulator_under_impairments(offset, ppm, snr):
    y = modulate(bits_of(SONG * 6), offset, ppm, snr)
    demod, decoder = RdsDemodulator(), RdsDecoder()
    for i in range(0, len(y), 1093):
        decoder.push(demod(y[i : i + 1093]))
    assert decoder.info.text == TEXT
    assert decoder.info.title == "Get Lucky"


def test_tags_meant_for_another_text_are_ignored():
    # As sent by WRFF Philadelphia: the last song's tags, over its slogan.
    slogan = "Philadelphia's Alternative"
    song = "XXBob Dylan's X Radiohead"
    stale = tag_groups(0x54A8, song, "Bob Dylan's", "Radiohead")
    decoder = decode(name_groups(0x54A8, "ALT") + text_groups(0x54A8, slogan) + stale)
    assert decoder.info.text == slogan
    assert (decoder.info.title, decoder.info.artist) == ("", "")


def test_call_signs_starting_with_1_are_uncertain():
    assert call_sign(0x1213) == "KAUL" and not call_sign_is_certain(0x1213)
    assert call_sign_is_certain(0x54A8) and call_sign_is_certain(0x2100)
