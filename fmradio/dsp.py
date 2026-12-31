"""Wideband FM: raw I/Q in, stereo audio and RDS baseband out. NumPy only.

Rates are chosen so every stage is an exact integer ratio of the 19 kHz pilot:
  I/Q 1.14 MHz -/5-> multiplex 228 kHz -x4/19-> audio 48 kHz
                                       -/12---> RDS baseband 19 kHz (16 per bit)
"""

import numpy as np

IQ_RATE = 1_140_000
MPX_RATE = 228_000
AUDIO_RATE = 48_000
RDS_RATE = 19_000
DECIMATION = IQ_RATE // MPX_RATE
# 5 ms of multiplex: whole numbers of pilot cycles, audio and RDS samples.
FRAME = 1140
IQ_FRAME = FRAME * DECIMATION


def lowpass(rate, passband, stopband, atten=60):
    """Linear-phase Kaiser low-pass with unity gain at DC."""
    width = 2 * np.pi * (stopband - passband) / rate
    n = int(np.ceil((atten - 8) / (2.285 * width))) | 1
    beta = 0.1102 * (atten - 8.7) if atten > 50 else 0.5842 * (atten - 21) ** 0.4 + 0.07886 * (atten - 21)
    t = np.arange(n) - n // 2
    h = np.sinc((passband + stopband) / rate * t) * np.kaiser(n, beta)
    return h / h.sum()


class Decimator:
    """Streaming FIR that keeps every `down`-th output. Input length must divide by `down`."""

    def __init__(self, taps, down, dtype=np.float32, start=0):
        self._taps = np.asarray(taps[::-1], np.float32)
        self._down = down
        self._start = start
        self._hist = np.zeros(len(taps) - 1, dtype)

    def __call__(self, x):
        n = len(self._taps)
        buf = np.concatenate((self._hist, x))
        self._hist = buf[len(buf) - n + 1 :]
        count = len(x) // self._down
        windows = np.lib.stride_tricks.sliding_window_view(buf, n)
        windows = windows[self._start :: self._down][:count]
        if np.iscomplexobj(buf):
            return np.einsum("ij,j->i", windows.real, self._taps) + 1j * np.einsum(
                "ij,j->i", windows.imag, self._taps
            )
        return np.einsum("ij,j->i", windows, self._taps)


class AudioResampler:
    """228 kHz -> 48 kHz, 15 kHz low-pass and de-emphasis in one polyphase filter."""

    UP, DOWN = 4, 19

    def __init__(self, deemphasis):
        rate = MPX_RATE * self.UP
        h = lowpass(rate, 15_000, 18_800, 60)
        decay = np.exp(-np.arange(int(rate * deemphasis * 7)) / (rate * deemphasis))
        h = np.convolve(h, decay / decay.sum()) * self.UP
        h = np.pad(h, (0, -len(h) % self.UP))
        self._phases = [
            Decimator(h[(self.DOWN * p) % self.UP :: self.UP], self.DOWN, start=self.DOWN * p // self.UP)
            for p in range(self.UP)
        ]

    def __call__(self, x):
        out = np.empty((len(x) // self.DOWN, self.UP), np.float32)
        for p, phase in enumerate(self._phases):
            out[:, p] = phase(x)
        return out.ravel()


class Channelizer:
    """Shift one station to 0 Hz, isolate it, and drop to the multiplex rate."""

    _taps = lowpass(IQ_RATE, 95_000, 130_000, 60)

    def __init__(self, offset_hz):
        """`offset_hz` is where the station sits relative to the tuned centre (10 kHz steps)."""
        period = IQ_RATE // 10_000
        n = np.arange(period)
        self._table = np.exp(-2j * np.pi * offset_hz * n / IQ_RATE).astype(np.complex64)
        self._pos = 0
        self._fir = Decimator(self._taps, DECIMATION, np.complex64)

    def __call__(self, iq):
        period = len(self._table)
        table = np.resize(np.roll(self._table, -self._pos), len(iq))
        self._pos = (self._pos + len(iq)) % period
        return self._fir(iq * table)


def to_complex(raw):
    """Interleaved unsigned 8-bit I/Q bytes to complex64 in roughly [-1, 1]."""
    return ((np.frombuffer(raw, np.uint8).astype(np.float32) - 127.5) / 128).view(np.complex64)


def signal_quality(channel):
    """Carrier-to-noise estimate in dB. FM has a constant envelope, so ripple is noise.

    Reads about 5.6 dB on an empty channel.
    """
    envelope = np.abs(channel)
    return float(10 * np.log10(envelope.mean() ** 2 / (envelope.var() + 1e-12) + 1e-12))


class Discriminator:
    """FM detector. Output 1.0 = 75 kHz deviation."""

    def __init__(self):
        self._last = np.zeros(1, np.complex64)

    def __call__(self, channel):
        x = np.concatenate((self._last, channel))
        self._last = x[-1:]
        return np.angle(x[1:] * np.conj(x[:-1])) * np.float32(MPX_RATE / (2 * np.pi * 75_000))


class StereoDecoder:
    """Tracks the 19 kHz pilot and recovers left/right. Input: whole FRAMEs of multiplex."""

    # Pilot SNR (dB, in 200 Hz) over which stereo fades in; weak stereo is mostly hiss.
    BLEND_FROM, BLEND_TO = 14.0, 26.0
    # The discriminator averages over one sample, which weakens 38 kHz by this much.
    # Left uncorrected it would limit channel separation to about 32 dB.
    _DETECTOR_GAIN = np.sinc(38_000 / MPX_RATE)

    def __init__(self, deemphasis):
        n = np.arange(FRAME)
        self._lo19 = np.exp(-2j * np.pi * 19_000 / MPX_RATE * n).astype(np.complex64)
        self._lo38 = 2 * np.pi * 38_000 / MPX_RATE * n
        self._sum = AudioResampler(deemphasis)
        self._diff = AudioResampler(deemphasis)
        self._phase = 0.0
        self._freq = 0.0
        self._level = 0j
        self._noise = 1e-3
        self.blend = 0.0

    @property
    def pilot_snr(self):
        return 10 * np.log10(abs(self._level) ** 2 / self._noise + 1e-9)

    def __call__(self, mpx):
        frames = mpx.reshape(-1, FRAME)
        pilots = frames @ self._lo19 / FRAME
        phases = np.empty(len(frames))
        slopes = np.empty(len(frames))
        for i, pilot in enumerate(pilots):
            # Second-order PLL, one step per frame. Phase refers to mid-frame.
            self._phase += self._freq
            rotated = complex(pilot) * np.exp(-1j * self._phase)
            error = float(np.angle(rotated))
            self._freq = float(np.clip(self._freq + 0.02 * error, -0.4, 0.4))
            self._phase += 0.2 * error
            self._level += 0.05 * (rotated - self._level)
            self._noise += 0.05 * (abs(rotated - self._level) ** 2 - self._noise)
            phases[i], slopes[i] = self._phase, self._freq
        self._phase %= 2 * np.pi

        # Nominal pilot injection is 0.09, i.e. 0.045 here; below 0.02 it isn't a pilot.
        target = (self.pilot_snr - self.BLEND_FROM) / (self.BLEND_TO - self.BLEND_FROM)
        target = min(max(target, 0.0), 1.0) if self._level.real > 0.02 else 0.0
        previous, self.blend = self.blend, self.blend + 0.2 * (target - self.blend)

        ramp = (np.arange(FRAME) - (FRAME - 1) / 2) / FRAME
        slow = phases[:, None] + slopes[:, None] * ramp
        # The subcarrier crosses zero upwards with the pilot, which makes it -sin(2(wt + a)).
        carrier = -2 / self._DETECTOR_GAIN * np.sin(self._lo38 + 2 * slow)
        main = self._sum(mpx)
        side = self._diff((frames * carrier).astype(np.float32).ravel())
        side *= np.linspace(previous, self.blend, len(side), dtype=np.float32)
        return np.column_stack((main + side, main - side))


class FmReceiver:
    """One tuned station: feed I/Q bytes, get (audio, rds_baseband)."""

    def __init__(self, offset_hz, deemphasis):
        self._channel = Channelizer(offset_hz)
        self._detect = Discriminator()
        self._stereo = StereoDecoder(deemphasis)
        self._rds = Decimator(lowpass(MPX_RATE, 2_400, 4_200, 50), MPX_RATE // RDS_RATE, np.complex64)
        self._pending = b""
        self.quality = 0.0

    @property
    def stereo(self):
        return self._stereo.blend > 0.5

    def process(self, raw):
        """Returns None until a whole frame has arrived."""
        raw = self._pending + raw
        usable = len(raw) - len(raw) % (IQ_FRAME * 2)
        self._pending = raw[usable:]
        if not usable:
            return None
        channel = self._channel(to_complex(raw[:usable]))
        quality = signal_quality(channel)
        self.quality = self.quality + 0.2 * (quality - self.quality) if self.quality else quality
        mpx = self._detect(channel)
        # 57 kHz is exactly a quarter of the multiplex rate, so the mixer is 1, -j, -1, j.
        mixer = np.tile(np.array([1, -1j, -1, 1j], np.complex64), len(mpx) // 4)
        return self._stereo(mpx), self._rds(mpx * mixer)
