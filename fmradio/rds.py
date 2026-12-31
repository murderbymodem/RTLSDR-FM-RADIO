"""RDS/RBDS: the data channel FM stations send alongside the audio.

`RdsDemodulator` turns 19 kHz complex baseband into bits; `RdsDecoder` turns
bits into station name, genre, radio text and RT+ artist/title tags.
"""

from dataclasses import dataclass, replace

import numpy as np

BITRATE = 1187.5
SPS = 16  # samples per bit at 19 kHz

OFFSETS = {"A": 0x0FC, "B": 0x198, "C": 0x168, "C'": 0x350, "D": 0x1B4}
_SLOTS = (("A",), ("B",), ("C", "C'"), ("D",))
_SLOT_OF = {offset: i for i, names in enumerate(_SLOTS) for offset in (OFFSETS[n] for n in names)}
RTPLUS_AID = 0x4BD7

_CHARS_80 = (
    "áàéèíìóòúùÑÇŞß¡Ĳâäêëîïôöûüñçşǧıĳ"
    "ªα©‰Ǧěňőπ€£$←↑→↓º¹²³±İńűµ¿÷°¼½¾§"
    "ÁÀÉÈÍÌÓÒÚÙŘČŠŽÐĿÂÄÊËÎÏÔÖÛÜřčšžđŀ"
    "ÃÅÆŒŷÝÕØÞŊŔĆŚŹŦðãåæœŵýõøþŋŕćśźŧ "
)

PTY_RDS = (
    "", "News", "Current affairs", "Information", "Sport", "Education", "Drama", "Culture",
    "Science", "Varied", "Pop", "Rock", "Easy listening", "Light classical",
    "Serious classical", "Other music", "Weather", "Finance", "Children's", "Social affairs",
    "Religion", "Phone-in", "Travel", "Leisure", "Jazz", "Country", "National music", "Oldies",
    "Folk", "Documentary", "", "",
)
PTY_RBDS = (
    "", "News", "Information", "Sports", "Talk", "Rock", "Classic rock", "Adult hits",
    "Soft rock", "Top 40", "Country", "Oldies", "Soft", "Nostalgia", "Jazz", "Classical",
    "Rhythm and blues", "Soft R&B", "Foreign language", "Religious music", "Religious talk",
    "Personality", "Public", "College", "Spanish talk", "Spanish music", "Hip hop", "", "",
    "Weather", "", "",
)


def pulse():
    """Impulse response of one shaped biphase bit (EN 50067 section 1.7), at 16 samples/bit."""
    td = 1 / BITRATE
    f = np.linspace(-2 / td, 2 / td, 801)
    t = np.arange(-24, 25) / (SPS * BITRATE)
    spectrum = np.cos(np.pi * f * td / 4) * np.sin(np.pi * f * td / 2)
    h = -(spectrum * np.sin(2 * np.pi * np.outer(t, f))).sum(axis=1)
    return (h / np.sqrt((h**2).sum())).astype(np.float32)


def checkword(data):
    reg = data << 10
    for bit in range(25, 9, -1):
        if reg & (1 << bit):
            reg ^= 0x5B9 << (bit - 10)
    return reg


def _error_patterns():
    """Syndrome -> error, for bursts of up to two bits (safe within the code's distance)."""
    table = {}
    for burst in (0b1, 0b11):
        for shift in range(27 - burst.bit_length()):
            error = burst << shift
            table[checkword(error >> 10) ^ (error & 0x3FF)] = error
    return table


_ERRORS = _error_patterns()


class RdsDemodulator:
    """Matched filter, bit timing, carrier recovery and differential decoding."""

    def __init__(self):
        self._taps = pulse()[::-1].copy()
        self._hist = np.zeros(len(self._taps) - 1, np.complex64)
        self._energy = np.zeros(SPS)
        self._next = 0  # index of the next bit centre within the upcoming filtered samples
        self._phase = 0.0
        self._freq = 0.0
        self._level = 1e-3
        self._last = 0

    def __call__(self, baseband):
        buf = np.concatenate((self._hist, baseband))
        self._hist = buf[len(buf) - len(self._hist) :]
        x = np.convolve(buf, self._taps, "valid")
        self._track_timing(x)
        picks = np.arange(self._next, len(x), SPS)
        self._next = int(picks[-1]) + SPS - len(x) if len(picks) else self._next - len(x)

        bits = []
        for sample in x[picks].tolist():
            s = sample * complex(np.cos(self._phase), -np.sin(self._phase))
            self._level += 0.02 * (abs(s) - self._level)
            error = s.imag * (1 if s.real > 0 else -1) / (self._level + 1e-9)
            error = min(max(error, -1.0), 1.0)
            self._freq = min(max(self._freq + 0.002 * error, -0.1), 0.1)
            self._phase += self._freq + 0.08 * error
            bit = int(s.real > 0)
            bits.append(bit ^ self._last)
            self._last = bit
        self._phase %= 2 * np.pi
        return bits

    def _track_timing(self, x):
        """Bit centres are where the filtered energy, folded at the bit period, peaks."""
        power = np.abs(x) ** 2
        whole = len(x) - len(x) % SPS
        if not whole:
            return
        # Fold relative to the current estimate so slot 0 stays "now".
        folded = np.roll(power[:whole].reshape(-1, SPS).mean(axis=0), -self._next)
        self._energy += min(1.0, whole / SPS / 200) * (folded - self._energy)
        shift = int(self._energy.argmax())
        if shift > SPS // 2:
            shift -= SPS
        if shift and self._energy.max() > 1.02 * self._energy[0]:
            self._energy = np.roll(self._energy, -shift)
            self._next += shift
            if self._next < 0:
                self._next += SPS


@dataclass(frozen=True)
class RdsInfo:
    pi: int | None = None
    name: str = ""  # programme service, up to 8 characters
    pty: int = 0
    text: str = ""  # last complete radio text
    title: str = ""  # from RT+ tags
    artist: str = ""


def call_sign(pi):
    """US call letters from a PI code, or None where the code doesn't encode them."""
    if pi is None:
        return None
    if pi & 0xFF00 == 0xAF00:  # AFxy stands for xy00
        pi = (pi & 0xFF) << 8
    elif pi & 0xF000 == 0xA000:  # Axyz stands for x0yz
        pi = (pi & 0x0F00) << 4 | (pi & 0xFF)
    if 0x1000 <= pi < 0x54A8:
        first, n = "K", pi - 0x1000
    elif 0x54A8 <= pi < 0x9950:
        first, n = "W", pi - 0x54A8
    else:
        return None
    return first + "".join(chr(65 + n // d % 26) for d in (676, 26, 1))


def call_sign_is_certain(pi):
    """Codes from 1000 to 1FFF belong to K stations, but others use them too: some traffic
    receivers only work if the first digit is 1, so stations force it, garbling the letters."""
    return pi is not None and pi >> 12 != 1


def _decode_chars(codes):
    return "".join(_CHARS_80[c - 0x80] if c >= 0x80 else chr(c) if 0x20 <= c < 0x7F else " " for c in codes)


class RdsDecoder:
    """Feed bits with `push`; read `info` and `synced`."""

    def __init__(self):
        self.info = RdsInfo()
        self.synced = False
        self._reg = 0
        self._count = 0
        self._candidates = []
        self._group = [None] * 4
        self._slot = 0
        self._left = 26
        self._quality = 1.0
        self._pi_seen = None
        self._ps = [None] * 4
        self._ps_seen = [None] * 4
        self._rt = {}
        self._rt_flag = None
        self._rtplus_group = None

    def push(self, bits):
        for bit in bits:
            self._reg = (self._reg << 1 | bit) & 0x3FFFFFF
            self._count += 1
            if self.synced:
                self._left -= 1
                if self._left == 0:
                    self._left = 26
                    self._on_block()
            else:
                self._search()

    @staticmethod
    def _syndrome(word):
        return checkword(word >> 10) ^ (word & 0x3FF)

    def _search(self):
        """Sync once three blocks line up in position and order."""
        slot = _SLOT_OF.get(self._syndrome(self._reg))
        if slot is None:
            return
        self._candidates = [c for c in self._candidates if self._count - c[0] <= 26 * 8]
        agreeing = sum(
            1
            for at, other in self._candidates
            if (self._count - at) % 26 == 0 and (slot - other - (self._count - at) // 26) % 4 == 0
        )
        self._candidates.append((self._count, slot))
        if agreeing >= 2:
            self.synced = True
            self._candidates = []
            self._quality = 1.0
            self._group = [None] * 4
            self._slot = (slot + 1) % 4
            self._left = 26

    def _on_block(self):
        slot, self._slot = self._slot, (self._slot + 1) % 4
        data, clean = self._check(slot)
        self._quality += 0.04 * (clean - self._quality)
        if self._quality < 0.25:
            self.synced = False
            return
        self._group[slot] = data
        if slot == 3:
            self._on_group(self._group)
            self._group = [None] * 4

    def _check(self, slot):
        syndrome = self._syndrome(self._reg)
        offsets = [OFFSETS[name] for name in _SLOTS[slot]]
        if syndrome in offsets:
            return self._reg >> 10, True
        # Repair only while reception is good: on noise, repairs invent data.
        if self._quality > 0.7:
            for offset in offsets:
                error = _ERRORS.get(syndrome ^ offset)
                if error is not None:
                    return (self._reg ^ error) >> 10, False
        return None, False

    def _on_group(self, group):
        a, b, c, d = group
        if a is not None:
            if a == self._pi_seen and a != self.info.pi:
                self.info = RdsInfo(pi=a)
                self._ps, self._ps_seen, self._rt = [None] * 4, [None] * 4, {}
            self._pi_seen = a
        if b is None or self.info.pi is None:
            return
        kind, version_b = b >> 12, b >> 11 & 1
        self.info = replace(self.info, pty=b >> 5 & 31)
        if kind == 0 and d is not None:
            self._on_name(b & 3, d)
        elif kind == 2:
            self._on_text(b, c, d, version_b)
        elif kind == 3 and not version_b and d == RTPLUS_AID:
            self._rtplus_group = b & 31
        elif self._rtplus_group is not None and b >> 11 == self._rtplus_group:
            if c is not None and d is not None:
                self._on_tags(b, c, d)

    def _on_name(self, index, chars):
        # Require each pair twice: names repeat constantly, so this costs little.
        if self._ps_seen[index] == chars:
            self._ps[index] = chars
            if None not in self._ps:
                codes = [byte for pair in self._ps for byte in (pair >> 8, pair & 0xFF)]
                self.info = replace(self.info, name=_decode_chars(codes).strip())
        self._ps_seen[index] = chars

    def _on_text(self, b, c, d, version_b):
        flag = b >> 4 & 1
        if flag != self._rt_flag:
            self._rt_flag = flag
            self._new_text()
        index = b & 15
        if version_b:
            words, size = (d,), 2
        else:
            words, size = (c, d), 4
        if None in words:
            return
        segment = [byte for word in words for byte in (word >> 8, word & 0xFF)]
        # Some stations change the text without toggling the flag.
        if self._rt.get(index, segment) != segment:
            self._new_text()
        self._rt[index] = segment
        codes = []
        for i in range(16):
            part = self._rt.get(i)
            if part is None:
                return
            codes += part
            if 0x0D in part:
                codes = codes[: codes.index(0x0D)]
                break
            if len(codes) >= 64 or (version_b and len(codes) >= 32):
                break
        # Keep leading spaces: RT+ positions count from the first character.
        self.info = replace(self.info, text=_decode_chars(codes).rstrip())
        self._apply_tags()

    def _new_text(self):
        self._rt = {}
        self._tags = None

    _tags = None

    def _on_tags(self, b, c, d):
        running = b >> 3 & 1
        self._tags = (
            ((b & 7) << 3 | c >> 13, c >> 7 & 63, c >> 1 & 63),
            ((c & 1) << 5 | d >> 11, d >> 5 & 63, d & 31),
        ) if running else ()
        self._apply_tags()

    def _apply_tags(self):
        """Cut artist and title out of the text. Skipped while either half is still arriving."""
        if self._tags is None or not self._rt:
            return
        found = {}
        text = self.info.text
        for kind, start, extra in self._tags:
            end = start + extra + 1
            if kind in (1, 4):
                # Stations change text and tags at different moments, and leave old tags on
                # their slogans. Tags that split a word, or overrun, are for some other text.
                inside = text[start - 1 : start + 1] if start else ""
                across = text[end - 1 : end + 1]
                if end > len(text) + 1 or any(len(cut) == 2 and cut.isalnum() for cut in (inside, across)):
                    found = {}
                    break
            found[kind] = text[start:end].strip()
        self.info = replace(self.info, title=found.get(1, ""), artist=found.get(4, ""))
