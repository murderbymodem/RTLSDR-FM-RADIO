import threading
import time

import pytest

from fmradio import rtlsdr
from fmradio.rtlsdr import DeviceError, RtlSdr


class FakeLib:
    """Stands in for librtlsdr. `failures[name]` is how many calls to fail first."""

    def __init__(self, **failures):
        self.failures, self.calls = failures, []
        self.busy, self.overlapped = False, False

    def rtlsdr_get_device_count(self):
        return 1

    def rtlsdr_get_tuner_gains(self, dev, gains):
        if gains is not None:
            gains[0], gains[1] = 87, 297
        return 2

    def __getattr__(self, name):
        def call(*args):
            self.overlapped |= self.busy
            self.busy = True
            time.sleep(0.001)
            self.busy = False
            self.calls.append((name, *args[1:]))
            if self.failures.get(name, 0) > 0:
                self.failures[name] -= 1
                return -9
            return 0

        return call


@pytest.fixture
def dongle(monkeypatch):
    monkeypatch.setattr(RtlSdr, "RETRY_DELAY", 0)

    def make(**failures):
        lib = FakeLib(**failures)
        monkeypatch.setattr(rtlsdr, "_load", lambda: lib)
        return RtlSdr(1_140_000), lib

    return make


def test_brief_usb_errors_are_retried(dongle):
    device, lib = dongle(rtlsdr_set_center_freq=2, rtlsdr_set_sample_rate=1, rtlsdr_set_tuner_gain=1)
    device.tune(97_820_000)
    device.set_gain(30)
    assert lib.calls.count(("rtlsdr_set_center_freq", 97_820_000)) == 3
    assert lib.calls[-1] == ("rtlsdr_set_tuner_gain", 297)


def test_lasting_failure_is_reported(dongle):
    device, _ = dongle(rtlsdr_set_center_freq=1000)
    with pytest.raises(DeviceError, match="couldn't tune"):
        device.tune(97_820_000)


def test_setup_commands_never_overlap(dongle):
    device, lib = dongle()
    threads = [threading.Thread(target=lambda: [device.tune(1) for _ in range(20)]) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not lib.overlapped and len(lib.calls) == 62  # plus opening it and the sample rate
