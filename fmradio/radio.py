"""The receiver engine: owns the dongle, the signal chain and playback.

All device access happens on one worker thread; the UI only posts requests.
Events arrive through `on_event(name, value)`, called from worker threads:

  "opened"  list of tuner gains in dB     "scanning"  progress, 0..1
  "tuned"   frequency in Hz               "stations"  frequencies found by a scan
  "status"  Status                        "notice"    message; reception continues
  "rds"     RdsInfo                       "failed"    message; the radio has stopped
"""

import queue
import threading
import time
from dataclasses import dataclass, field

from .audio import AudioError, Player
from .config import REGIONS
from .dsp import IQ_RATE, Channelizer, Discriminator, FmReceiver, signal_quality, to_complex
from .rds import RdsDecoder, RdsDemodulator
from .record import History
from .rtlsdr import DeviceError, RtlSdr
from .scope import Scope

CHUNK = 65_536  # bytes, 29 ms
# Listen away from the tuned centre, where the dongle has a small spur.
LISTEN_OFFSET = 280_000
STATION_QUALITY = 13.0  # dB; an empty channel reads about 5.6
MAX_OFFSET = 0.4  # of 75 kHz: a carrier further off belongs to the next channel


@dataclass(frozen=True)
class Status:
    quality: float
    stereo: bool
    rds: bool


@dataclass
class ScanProgress:
    done: int = 0  # groups of channels surveyed
    stations: list = field(default_factory=list)


class Radio:
    # Give up on the dongle after more than MAX_TRIPS failures within TRIP_WINDOW seconds.
    MAX_TRIPS, TRIP_WINDOW = 4, 60
    RECONNECT_DELAY = 0.3  # seconds, growing with each failure

    def __init__(self, config, on_event, open_device=RtlSdr, open_player=Player):
        self._emit = on_event
        self._open_device = open_device
        self._open_player = open_player
        self._region = REGIONS[config.region]
        self._frequency = config.frequency
        self._gain = config.gain
        self._volume = config.volume
        self._muted = False
        self._requests = queue.Queue()
        self._chunks = queue.Queue(maxsize=35)  # one second
        self._stopping = False
        self._player = None
        self._thread = None
        self.scope = Scope()
        self.history = History()  # of the current station; replaced on every retune

    # --- requests, from the UI thread ---

    def start(self):
        self._stopping = False
        self._thread = threading.Thread(target=self._run, name="radio", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopping = True
        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

    def tune(self, hz):
        self._requests.put(("tune", hz))

    def seek(self, direction):
        self._requests.put(("seek", direction))

    def scan(self):
        self._requests.put(("scan", None))

    def set_gain(self, db):
        self._requests.put(("gain", db))

    def set_region(self, key):
        self._requests.put(("region", REGIONS[key]))

    def set_volume(self, volume, muted):
        self._volume, self._muted = volume, muted
        if self._player:
            self._player.volume, self._player.muted = volume, muted

    # --- worker thread ---

    def _run(self):
        try:
            self._player = self._open_player(lambda message: self._requests.put(("fail", message)))
            self.set_volume(self._volume, self._muted)
            self._stay_connected()
        except (DeviceError, AudioError) as error:
            self._emit("failed", str(error))
        finally:
            if self._player:
                self._player.close()
                self._player = None

    def _stay_connected(self):
        """Run until stopped, reopening the dongle if its USB link trips."""
        self._was_open = False
        self._unfinished = None
        trips = []
        while not self._stopping:
            try:
                self._session()
            except DeviceError:
                now = time.monotonic()
                trips = [t for t in trips if now - t < self.TRIP_WINDOW] + [now]
                if not self._was_open or len(trips) > self.MAX_TRIPS:
                    raise
                self._emit("notice", "Reconnecting to the dongle…")
                time.sleep(self.RECONNECT_DELAY * len(trips))
                if self._unfinished:  # a scan or seek: carry on with it
                    self._requests.put(self._unfinished)

    def _session(self):
        """One connection to the dongle, from open to close."""
        device = reader = None
        try:
            device = self._device = self._open_device(IQ_RATE)
            device.set_gain(self._gain)
            self._chunks = queue.Queue(maxsize=35)
            self._tune(self._frequency)
            reader = threading.Thread(target=self._read, args=(device, self._chunks), name="usb", daemon=True)
            reader.start()
            self._was_open = True
            self._emit("opened", device.gains)
            while not self._stopping:
                self._handle_requests()
                self._receive()
        finally:
            if reader:
                while reader.is_alive():  # a cancel sent before streaming begins is ignored
                    device.cancel()
                    reader.join(timeout=0.1)
            if device:
                device.close()

    @staticmethod
    def _read(device, chunks):
        def deliver(data):
            try:
                chunks.put_nowait(data)
            except queue.Full:
                pass  # fell behind: a gap is better than growing lag

        try:
            device.stream(deliver, CHUNK)
        except DeviceError:
            pass
        while True:  # streaming only ends when stopped or unplugged
            try:
                chunks.put_nowait(None)
                return
            except queue.Full:
                chunks.get()

    def _next_chunk(self):
        try:
            chunk = self._chunks.get(timeout=3)
        except queue.Empty:
            chunk = None
        if chunk is None and not self._stopping:
            raise DeviceError("The dongle stopped sending. Replug it, then try again.")
        return chunk

    def _handle_requests(self):
        tune_to = None
        while True:
            try:
                kind, value = self._requests.get_nowait()
            except queue.Empty:
                break
            if kind == "tune":
                tune_to = value  # dragging the dial sends many; only the last matters
            elif kind == "gain":
                self._gain = value
                self._device.set_gain(value)
            elif kind == "region":
                self._region = value
                tune_to = tune_to or self._frequency
            elif kind in ("seek", "scan"):
                if kind == "scan" and value is None:
                    value = ScanProgress()
                self._unfinished = (kind, value)
                self._seek(value) if kind == "seek" else self._scan(value)
                self._unfinished = None
            elif kind == "fail":
                raise AudioError(value)
        if tune_to is not None:
            self._tune(tune_to)

    def _tune(self, hz):
        self._frequency = hz
        self._device.tune(hz - LISTEN_OFFSET)
        self._discard_stale()
        self.history = History()
        self._receiver = FmReceiver(LISTEN_OFFSET, self._region.deemphasis)
        self._demodulator = RdsDemodulator()
        self._decoder = RdsDecoder()
        self._info = self._decoder.info
        self._status_at = 0.0
        self._emit("tuned", hz)

    def _discard_stale(self):
        """Drop samples from before a retune, plus the chunk that straddles it."""
        while True:
            try:
                if self._chunks.get_nowait() is None:
                    raise DeviceError("The dongle was unplugged. Plug it in, then try again.")
            except queue.Empty:
                break
        self._skip = 2

    def _fresh_chunk(self):
        while True:
            chunk = self._next_chunk()
            if chunk is None or self._skip == 0:
                return chunk
            self._skip -= 1

    def _receive(self):
        chunk = self._fresh_chunk()
        if chunk:
            self.scope.observe(self._frequency - LISTEN_OFFSET, chunk)
        output = self._receiver.process(chunk) if chunk else None
        if output is None:
            return
        audio, baseband = output
        self._player.play(audio)
        self.history.append(audio)
        self._decoder.push(self._demodulator(baseband))
        if self._decoder.info != self._info:
            self._info = self._decoder.info
            self._emit("rds", self._info)
        now = time.monotonic()
        if now - self._status_at > 0.25:
            self._status_at = now
            self._emit("status", Status(self._receiver.quality, self._receiver.stereo, self._decoder.synced))

    # --- finding stations ---

    def _groups(self):
        """The band's channels, split into runs one tuning can observe (none at the centre)."""
        region = self._region
        channels = list(range(region.low, region.high + 1, region.step))
        size = 800_000 // region.step
        return [channels[i : i + size] for i in range(0, len(channels), size)]

    def _survey(self, channels):
        """Stations among `channels`, as {frequency: quality}."""
        step = self._region.step
        centre = channels[0] + (800_000 // step - 1) * step // 2
        self._device.tune(centre)
        self._discard_stale()
        raw = b"".join(filter(None, (self._fresh_chunk() for _ in range(2))))
        found = {}
        if raw:
            self.scope.survey(centre, raw)
            iq = to_complex(raw)
            iq = iq[: len(iq) - len(iq) % 5]
            for hz in channels:
                channel = Channelizer(hz - centre)(iq)[100:]
                quality = signal_quality(channel)
                if quality > STATION_QUALITY and abs(Discriminator()(channel)[1:].mean()) < MAX_OFFSET:
                    found[hz] = quality
        return {
            hz: q for hz, q in found.items()
            if all(q >= other for near, other in found.items() if abs(near - hz) < 150_000)
        }

    def _interrupted(self):
        return self._stopping or not self._requests.empty()

    def _scan(self, progress):
        groups = self._groups()
        while progress.done < len(groups):
            if self._interrupted():
                break
            progress.stations += self._survey(groups[progress.done])
            progress.done += 1
            self._emit("scanning", min(progress.done / len(groups), 0.99))
        else:
            self._emit("stations", progress.stations)
        self._emit("scanning", 1.0)
        self._tune(self._frequency)

    def _seek(self, direction):
        groups = self._groups()
        here = self._frequency
        start = next((i for i, g in enumerate(groups) if g[0] <= here <= g[-1] + self._region.step - 1), 0)
        # Visit the starting group first and last, for the channels either side of here.
        for hop in range(len(groups) + 1):
            if self._interrupted():
                break
            found = sorted(self._survey(groups[(start + direction * hop) % len(groups)]), reverse=direction < 0)
            if hop == 0:
                found = [hz for hz in found if (hz - here) * direction > 0]
            if found and found[0] != here:
                self._tune(found[0])
                return
        else:
            self._emit("notice", "No other stations found. Try moving the antenna.")
        self._tune(here)
