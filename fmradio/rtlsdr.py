"""Minimal ctypes binding to librtlsdr (the library behind rtl_fm)."""

import ctypes as C
import os
import threading
import time

_READ_CB = C.CFUNCTYPE(None, C.POINTER(C.c_ubyte), C.c_uint32, C.c_void_p)
# FMRADIO_LIBRTLSDR lets the user (or a package) point at a specific build.
_NAMES = ("librtlsdr.so.2", "librtlsdr.so.0", "librtlsdr.so")


class DeviceError(Exception):
    """A dongle problem, worded for the user."""


def _load():
    override = os.environ.get("FMRADIO_LIBRTLSDR")
    for name in (override,) if override else _NAMES:
        try:
            lib = C.CDLL(name)
            break
        except OSError:
            continue
    else:
        raise DeviceError(
            "The RTL-SDR driver library (librtlsdr) isn't installed. "
            "On Debian or Ubuntu, install the rtl-sdr package."
        )
    dev = C.c_void_p
    lib.rtlsdr_open.argtypes = [C.POINTER(dev), C.c_uint32]
    lib.rtlsdr_close.argtypes = [dev]
    lib.rtlsdr_set_sample_rate.argtypes = [dev, C.c_uint32]
    lib.rtlsdr_set_center_freq.argtypes = [dev, C.c_uint32]
    lib.rtlsdr_set_tuner_gain_mode.argtypes = [dev, C.c_int]
    lib.rtlsdr_set_tuner_gain.argtypes = [dev, C.c_int]
    lib.rtlsdr_get_tuner_gains.argtypes = [dev, C.POINTER(C.c_int)]
    lib.rtlsdr_reset_buffer.argtypes = [dev]
    lib.rtlsdr_read_async.argtypes = [dev, _READ_CB, C.c_void_p, C.c_uint32, C.c_uint32]
    lib.rtlsdr_cancel_async.argtypes = [dev]
    return lib


class RtlSdr:
    """One open dongle. `stream` blocks; `cancel` may be called from any thread."""

    ATTEMPTS = 6
    RETRY_DELAY = 0.05

    def __init__(self, sample_rate):
        # Setup commands are several USB transfers each, so they must not interleave.
        self._control = threading.Lock()
        self._lib = _load()
        if self._lib.rtlsdr_get_device_count() == 0:
            raise DeviceError("No RTL-SDR dongle found. Plug it in, then try again.")
        self._dev = C.c_void_p()
        code = self._lib.rtlsdr_open(C.byref(self._dev), 0)
        if code == -3:
            raise DeviceError(
                "The dongle was found, but this user isn't allowed to open it. "
                "Install the rtl-sdr udev rules, then unplug it and plug it back in."
            )
        if code < 0:
            raise DeviceError(
                "The dongle is in use. Close rtl_fm, SDR++ or any other SDR program. If none "
                "is running, the kernel's TV driver has it: blacklist dvb_usb_rtl28xxu."
            )
        self._command("set the sample rate", self._lib.rtlsdr_set_sample_rate, sample_rate)
        count = self._lib.rtlsdr_get_tuner_gains(self._dev, None)
        gains = (C.c_int * max(count, 1))()
        self._lib.rtlsdr_get_tuner_gains(self._dev, gains)
        self.gains = [g / 10 for g in gains[: max(count, 0)]]

    def _command(self, action, function, *args):
        """Run a setup command. The tuner link drops the odd one, so failure means repeated failure."""
        for attempt in range(self.ATTEMPTS):
            if attempt:
                time.sleep(self.RETRY_DELAY)
            with self._control:
                if function(self._dev, *args) >= 0:
                    return
        raise DeviceError(f"The dongle stopped responding (couldn't {action}). Replug it, then try again.")

    def tune(self, hz):
        self._command("tune", self._lib.rtlsdr_set_center_freq, int(hz))

    def set_gain(self, db):
        """Set tuner gain in dB, or None for automatic."""
        self._command("set gain", self._lib.rtlsdr_set_tuner_gain_mode, int(db is not None))
        if db is not None:
            nearest = min(self.gains, key=lambda g: abs(g - db))
            self._command("set gain", self._lib.rtlsdr_set_tuner_gain, round(nearest * 10))

    def stream(self, callback, chunk_bytes):
        """Deliver chunks of interleaved unsigned 8-bit I/Q until cancelled or unplugged."""

        @_READ_CB
        def on_data(buf, length, _ctx):
            callback(C.string_at(buf, length))

        self._command("start", self._lib.rtlsdr_reset_buffer)
        self._lib.rtlsdr_read_async(self._dev, on_data, None, 0, chunk_bytes)

    def cancel(self):
        self._lib.rtlsdr_cancel_async(self._dev)

    def close(self):
        if self._dev:
            self._lib.rtlsdr_close(self._dev)
            self._dev = C.c_void_p()
