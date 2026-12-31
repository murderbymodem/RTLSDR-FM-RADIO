"""Playback through PulseAudio/PipeWire, or plain ALSA where neither runs."""

import ctypes as C
import queue
import threading

import numpy as np

RATE = 48_000
_BUFFER_MS = 120


class AudioError(Exception):
    pass


class _PulseSpec(C.Structure):
    _fields_ = [("format", C.c_int), ("rate", C.c_uint32), ("channels", C.c_uint8)]


class _PulseBuffer(C.Structure):
    _fields_ = [(n, C.c_uint32) for n in ("maxlength", "tlength", "prebuf", "minreq", "fragsize")]


class _Pulse:
    def __init__(self):
        self._lib = C.CDLL("libpulse-simple.so.0")
        self._lib.pa_simple_new.restype = C.c_void_p
        self._lib.pa_simple_new.argtypes = [
            C.c_char_p, C.c_char_p, C.c_int, C.c_char_p, C.c_char_p,
            C.POINTER(_PulseSpec), C.c_void_p, C.POINTER(_PulseBuffer), C.POINTER(C.c_int),
        ]
        self._lib.pa_simple_write.argtypes = [C.c_void_p, C.c_char_p, C.c_size_t, C.POINTER(C.c_int)]
        self._lib.pa_simple_free.argtypes = [C.c_void_p]
        unset = 0xFFFFFFFF
        size = RATE * 8 * _BUFFER_MS // 1000
        error = C.c_int()
        self._handle = self._lib.pa_simple_new(
            None, b"FM Radio", 1, None, b"FM Radio",
            C.byref(_PulseSpec(5, RATE, 2)),  # 5 = float32le
            None, C.byref(_PulseBuffer(unset, size, unset, unset, unset)), C.byref(error),
        )
        if not self._handle:
            raise OSError(f"PulseAudio error {error.value}")

    def write(self, data):
        if self._lib.pa_simple_write(self._handle, data, len(data), None) < 0:
            raise OSError("PulseAudio write failed")

    def close(self):
        self._lib.pa_simple_free(self._handle)


class _Alsa:
    def __init__(self):
        self._lib = C.CDLL("libasound.so.2")
        self._lib.snd_pcm_writei.restype = C.c_long
        self._lib.snd_pcm_writei.argtypes = [C.c_void_p, C.c_char_p, C.c_ulong]
        self._lib.snd_pcm_recover.argtypes = [C.c_void_p, C.c_int, C.c_int]
        self._lib.snd_pcm_close.argtypes = [C.c_void_p]
        self._lib.snd_pcm_set_params.argtypes = [C.c_void_p] + [C.c_int] * 2 + [C.c_uint] * 2 + [C.c_int, C.c_uint]
        self._handle = C.c_void_p()
        if self._lib.snd_pcm_open(C.byref(self._handle), b"default", 0, 0) < 0:
            raise OSError("no ALSA device")
        # 14 = float32le, 3 = interleaved
        if self._lib.snd_pcm_set_params(self._handle, 14, 3, 2, RATE, 1, _BUFFER_MS * 1000) < 0:
            self.close()
            raise OSError("ALSA device refused the format")

    def write(self, data):
        frames = len(data) // 8
        while frames:
            done = self._lib.snd_pcm_writei(self._handle, data, frames)
            if done < 0:
                if self._lib.snd_pcm_recover(self._handle, int(done), 1) < 0:
                    raise OSError("ALSA write failed")
                continue
            data = data[done * 8 :]
            frames -= done

    def close(self):
        self._lib.snd_pcm_close(self._handle)


def _open():
    for backend in (_Pulse, _Alsa):
        try:
            return backend()
        except OSError:
            continue
    raise AudioError("No sound output found. Check that PipeWire or PulseAudio is running.")


def stretch(block, samples):
    """Resample a block by a few samples; inaudible, and keeps two clocks in step."""
    n = len(block)
    at = np.linspace(0, n - 1, n + samples)
    return np.column_stack([np.interp(at, np.arange(n), block[:, c]) for c in (0, 1)]).astype(np.float32)


class Player:
    """Plays (n, 2) float32 blocks from its own thread. The caller never waits."""

    # Queued seconds. The dongle and sound card clocks drift apart, so steer to the middle.
    LOW, HIGH, LIMIT = 0.06, 0.20, 0.60

    def __init__(self, on_error, backend=_open):
        self._backend = backend()
        self._on_error = on_error
        self._queue = queue.Queue()
        self._lock = threading.Lock()
        self._queued = 0
        self._gain = 0.0
        self.volume = 0.6
        self.muted = False
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self._thread.start()

    @property
    def queued_seconds(self):
        return self._queued / RATE

    def play(self, block):
        if self.queued_seconds > self.LIMIT:  # output stalled: drop rather than lag
            return
        if self.queued_seconds < self.LOW:
            block = stretch(block, 1)
        elif self.queued_seconds > self.HIGH:
            block = stretch(block, -1)
        with self._lock:
            self._queued += len(block)
        self._queue.put(block)

    def close(self):
        self._queue.put(None)
        self._thread.join(timeout=2)

    def _run(self):
        try:
            while (block := self._queue.get()) is not None:
                target = 0.0 if self.muted else self.volume**3  # cubic follows loudness
                ramp = np.linspace(self._gain, target, len(block), dtype=np.float32)[:, None]
                self._gain = target
                self._backend.write(np.clip(block * ramp, -1, 1).astype("<f4").tobytes())
                with self._lock:
                    self._queued -= len(block)
        except OSError:
            self._on_error("Sound output stopped. Check your audio device, then try again.")
        finally:
            self._backend.close()
