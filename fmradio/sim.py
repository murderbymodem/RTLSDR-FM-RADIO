"""A pretend dongle on a pretend FM band, for `fmradio --demo` and the tests."""

import threading
import time
from dataclasses import dataclass

import numpy as np

from .dsp import IQ_RATE, MPX_RATE
from .rds import _CHARS_80, OFFSETS, RTPLUS_AID, SPS, checkword, pulse


def group_bits(a, b, c, d):
    bits = []
    for data, name in zip((a, b, c, d), "ABCD"):
        word = data << 10 | (checkword(data) ^ OFFSETS[name])
        bits += [word >> i & 1 for i in range(25, -1, -1)]
    return bits


def _pairs(text, size):
    raw = bytes(ord(c) if c < "\x7f" else 0x80 + _CHARS_80.index(c) for c in text).ljust(size)
    return [raw[i] << 8 | raw[i + 1] for i in range(0, size, 2)]


def name_groups(pi, name, pty=5):
    return [(pi, pty << 5 | i, 0xE0E0, w) for i, w in enumerate(_pairs(name, 8))]


def text_groups(pi, text, flag=0, pty=5):
    text += "\r"
    words = _pairs(text, -(-len(text) // 4) * 4)
    return [(pi, 2 << 12 | pty << 5 | flag << 4 | i, words[2 * i], words[2 * i + 1]) for i in range(len(words) // 2)]


def tag_groups(pi, text, title, artist, running=1, pty=5):
    s1, l1, s2, l2 = text.index(title), len(title) - 1, text.index(artist), len(artist) - 1
    b = 11 << 12 | pty << 5 | running << 3
    c = 1 << 13 | s1 << 7 | l1 << 1
    d = 4 << 11 | s2 << 5 | l2
    return [(pi, 3 << 12 | pty << 5 | 11 << 1, 0, RTPLUS_AID), (pi, b, c, d)]


def bits_of(groups):
    return [bit for g in groups for bit in group_bits(*g)]


def rds_waveform(bits):
    """Looping 228 kHz baseband for these bits."""
    levels = np.cumsum(bits) % 2 * 2 - 1
    up = MPX_RATE // 19_000
    x = np.zeros(len(bits) * SPS * up)
    x[:: SPS * up] = levels
    taps = pulse()
    fine = np.interp(np.arange((len(taps) - 1) * up + 1) / up, np.arange(len(taps)), taps)
    kernel = np.zeros(len(x))
    kernel[: len(fine)] = fine
    kernel = np.roll(kernel, -(len(fine) // 2))
    y = np.fft.irfft(np.fft.rfft(x) * np.fft.rfft(kernel), len(x))
    return y / np.abs(y).max()


def multiplex(left, right, bits=None, pilot=0.09):
    """FM multiplex at 228 kHz; 1.0 = 75 kHz deviation. `left`/`right` are at 228 kHz."""
    wt = 2 * np.pi * 19_000 / MPX_RATE * np.arange(len(left))
    out = 0.4 * (left + right) + 0.4 * (left - right) * np.sin(2 * wt) * bool(pilot) + pilot * np.sin(wt)
    if bits is not None:
        out = out + 0.05 * rds_waveform(bits) * np.sin(3 * wt)
    return out.astype(np.float32)


@dataclass(frozen=True)
class Station:
    hz: int
    name: str
    pi: int
    pty: int
    songs: tuple  # of (title, artist)
    level: float = 0.3
    root: float = 110.0


BAND = (
    Station(88_500_000, "THE WAVE", 0x5D1C, 14, (("So What", "Miles Davis"), ("Take Five", "Dave Brubeck")), 0.12, 98.0),
    Station(94_900_000, "NEON 949", 0x7A31, 9, (("Get Lucky", "Daft Punk"), ("Midnight City", "M83")), 0.30, 130.8),
    Station(98_100_000, "ROCK 98", 0x63C4, 6, (("Dreams", "Fleetwood Mac"), ("Bohemian Rhapsody", "Queen")), 0.30, 110.0),
    Station(103_500_000, "SOUL FM", 0x8F02, 16, (("Halo", "Beyoncé"), ("Superstition", "Stevie Wonder")), 0.20, 87.3),
)


def _programme(root, samples):
    """A soft looping arpeggio, panned from side to side."""
    t = np.arange(samples) / MPX_RATE
    left, right = np.zeros(samples), np.zeros(samples)
    note = samples // 16
    env = np.exp(-np.arange(note) / MPX_RATE * 5) * np.minimum(1, np.arange(note) / 600)
    for i in range(16):
        ratio = (1, 1.5, 2, 2.5, 3, 2.5, 2, 1.5)[i % 8] * (1 if i < 8 else 4 / 3)
        part = slice(i * note, (i + 1) * note)
        tone = sum(np.sin(2 * np.pi * root * 2 * ratio * h * t[part]) / h**2 for h in (1, 2, 3)) * env * 0.5
        pan = i % 4 / 3
        left[part] += tone * (1 - pan)
        right[part] += tone * pan
    return left, right


def station_loop(station, song):
    title, artist = station.songs[song % len(station.songs)]
    text = f"Now playing: {title} by {artist}"
    groups = name_groups(station.pi, station.name, station.pty) * 2
    groups += text_groups(station.pi, text, song % 2, station.pty)
    groups += tag_groups(station.pi, text, title, artist, 1, station.pty)
    bits = bits_of(groups * 2)
    return multiplex(*_programme(station.root, len(bits) * SPS * 12), bits)


class SimulatedDongle:
    """Same interface as `RtlSdr`, delivering samples in real time."""

    gains = [0.0, 8.7, 19.7, 29.7, 40.2, 49.6]
    SONG_SECONDS = 45

    def __init__(self, sample_rate, band=BAND, noise=0.02):
        assert sample_rate == IQ_RATE
        self._band = band
        self._noise = noise
        self._centre = 0
        self._loops = {}
        self._stop = threading.Event()
        self._rng = np.random.default_rng(0)
        self._static = self._rng.normal(size=1 << 18).astype(np.float32) * noise

    def tune(self, hz):
        self._centre = int(hz)

    def set_gain(self, db):
        pass

    def cancel(self):
        self._stop.set()

    def close(self):
        pass

    def samples(self, start, count, song=0):
        """`count` I/Q samples beginning `start` samples after switch-on, as bytes."""
        centre = self._centre
        at = self._rng.integers(0, len(self._static) - 2 * count)
        iq = self._static[at : at + 2 * count].copy().view(np.complex64)
        for station in self._band:
            offset = station.hz - centre
            if abs(offset) > 600_000:
                continue
            key = (station.hz, song % len(station.songs))
            if key not in self._loops:
                loop = station_loop(station, song)
                # Phase by running sum, so any stretch can be cut out without state.
                self._loops[key] = np.append(0, np.cumsum(loop, dtype=np.float64))
            phase = self._loops[key]
            n = (start + np.arange(count)) / (IQ_RATE // MPX_RATE) % (len(phase) - 1)
            whole = n.astype(np.int64)
            angle = phase[whole] + (phase[whole + 1] - phase[whole]) * (n - whole)
            angle = angle * 2 * np.pi * 75_000 / MPX_RATE
            angle += 2 * np.pi * (offset * ((start + np.arange(count)) % IQ_RATE) % IQ_RATE) / IQ_RATE
            iq += station.level * np.exp(1j * angle).astype(np.complex64)
        return np.clip(iq.view(np.float32) * 128 + 127.5, 0, 255).astype(np.uint8).tobytes()

    def stream(self, callback, chunk_bytes):
        count, sent = chunk_bytes // 2, 0
        began = time.monotonic()
        while not self._stop.is_set():
            callback(self.samples(sent, count, int(sent / IQ_RATE / self.SONG_SECONDS)))
            sent += count
            self._stop.wait(max(0, began + sent / IQ_RATE - time.monotonic()))
