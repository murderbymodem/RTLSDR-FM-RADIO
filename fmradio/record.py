"""Save identified songs as tagged MP3 files.

The radio always remembers the last few minutes (`History`), so a recording can start
where the song did, not where the button was pressed or the title arrived. `Recorder`
works out where each song begins and ends; `write_mp3` encodes and tags one.

Positions are sample counts since tuning to the station.
"""

import collections
import os
import re
import struct
import threading
from dataclasses import dataclass
from pathlib import Path

import lameenc
import numpy as np

from .audio import RATE
from .songs import Song, _normalise

BITRATE = 192
PARTIAL = "partial"  # subfolder for incomplete songs, and for files still being written
LEVEL = 0.85  # loud stations peak slightly above full scale; leave room


class History:
    """The most recent audio from one station, as 16-bit stereo. Safe across threads."""

    def __init__(self, seconds=600):
        self._limit = seconds * RATE
        self._blocks = collections.deque()
        self._lock = threading.Lock()
        self.start = 0  # position of the oldest sample still held
        self.position = 0  # position just after the newest

    def append(self, audio):
        block = (np.clip(audio * LEVEL, -1, 1) * 32767).astype("<i2")
        with self._lock:
            self._blocks.append(block)
            self.position += len(block)
            while self.position - self.start - len(self._blocks[0]) >= self._limit:
                self.start += len(self._blocks.popleft())

    def cut(self, start, end):
        with self._lock:
            blocks, first = list(self._blocks), self.start
        wanted, at = [], first
        for block in blocks:
            if at + len(block) > start and at < end:
                wanted.append(block[max(start - at, 0) : end - at])
            at += len(block)
        return np.concatenate(wanted) if wanted else np.zeros((0, 2), "<i2")

    def before(self, delay, count):
        """The `count` samples that came `delay` samples ago, as floats, or None. Quick: reads only the end."""
        blocks, held = [], 0
        with self._lock:
            for block in reversed(self._blocks):
                blocks.append(block)
                held += len(block)
                if held >= delay + count:
                    break
            else:
                return None
        first = held - delay - count
        return np.concatenate(blocks[::-1])[first : first + count].astype(np.float32) / 32767

    def latest(self, seconds):
        """(position, float samples) for the last few seconds, or None if there aren't that many."""
        end, count = self.position, round(seconds * RATE)
        if end - self.start < count:
            return None
        return end - count, self.cut(end - count, end).astype(np.float32) / 32767


@dataclass
class Take:
    """A stretch of audio ready to save."""

    song: Song
    art: bytes | None
    source: str
    history: History
    start: int
    end: int
    partial: bool
    earlier: "Take | None" = None  # part of this same broadcast, saved when recording was paused
    path: Path | None = None  # where it was saved
    station: str = ""  # names the subfolder to file it under


@dataclass
class _Airing:
    song: Song
    art: bytes | None
    start: int
    lead: float  # seconds to include before `start`
    joined: bool  # tuned in after it had begun
    seen: int  # last position it was known to be playing
    left: int | None = None  # where the station stopped naming it
    saved: Take | None = None  # what was saved when recording was paused


def _same(a, b):
    return (_normalise(a.title), _normalise(a.artist)) == (_normalise(b.title), _normalise(b.artist))


class Recorder:
    """Follows songs on the current station and hands finished ones to `save(take)`."""

    # Stations announce a song within a few seconds of it starting, early or late.
    LEAD = TAIL = 5
    EXACT_LEAD = 1  # Shazam tells us exactly how far in the song is
    # Stations alternate song names with slogans. Only a long absence means it's over.
    GONE, GONE_TAIL = 90, 20
    SHORTEST = 20

    def __init__(self, save):
        self._save = save
        self.enabled = False
        self._history = None
        self._source = ""
        self._current = None
        self._waiting = []  # takes whose last seconds haven't been broadcast yet

    def tune(self, history):
        self.leave()
        self._history = history

    def leave(self):
        """Leaving the station (or switching off): save what there is."""
        if self._current:
            self._close(self._history.position, cut_short=self._current.left is None)
        self._flush(everything=True)
        self._history = None

    def set_enabled(self, enabled):
        if self.enabled and not enabled and self._current:
            current = self._current
            current.saved = self._close(self._history.position, cut_short=current.left is None)
            self._current = current  # still playing, should recording be switched back on
            self._flush(everything=True)
        self.enabled = enabled

    def heard(self, song, art, source, start=None, exact=False):
        """This song is playing. `start` is None if it was already on when we tuned in."""
        history = self._history
        if history is None:
            return
        self._source = source
        current = self._current
        joined = start is None or start < history.start
        start = history.start if joined else start
        if current and _same(current.song, song):
            current.seen, current.left = history.position, None
            current.art = current.art or art
            return
        if current:
            if exact:  # different versions of a song can put the start out by a little
                start = max(start, current.seen)
            left = current.left
            gone = left is not None and start - left > self.GONE * RATE
            self._close(left + self.GONE_TAIL * RATE if gone else start + self.TAIL * RATE)
        lead = self.EXACT_LEAD if exact else self.LEAD
        self._current = _Airing(song, art, start, 0 if joined else lead, joined, history.position)

    def off_air(self, position):
        """The station stopped naming the current song (perhaps only for a slogan)."""
        if self._current and self._current.left is None:
            self._current.left = position

    def tick(self):
        """Call about once a second."""
        if self._history is None:
            return
        current = self._current
        if current and current.left is not None and self._history.position - current.left > self.GONE * RATE:
            self._close(current.left + self.GONE_TAIL * RATE)
        self._flush()

    def _close(self, end, cut_short=False):
        airing, self._current = self._current, None
        if not self.enabled:
            return None
        start = max(airing.start - round(airing.lead * RATE), 0)
        partial = airing.joined or cut_short or start < self._history.start
        take = Take(airing.song, airing.art, self._source, self._history, start, end, partial, airing.saved)
        self._waiting.append(take)
        return take

    def _flush(self, everything=False):
        waiting, self._waiting = self._waiting, []
        for take in waiting:
            if not everything and take.history.position < take.end:
                self._waiting.append(take)
                continue
            take.end = min(take.end, take.history.position)
            if take.end - max(take.start, take.history.start) >= self.SHORTEST * RATE:
                self._save(take)


def _frame(name, body):
    return name + struct.pack(">IH", len(body), 0) + body


def _text(value):
    return value.encode("utf-16")  # with byte order mark


def id3(song, art, comment):
    """An ID3v2.3 tag, the version every player reads."""
    frames = b""
    for name, value in ((b"TIT2", song.title), (b"TPE1", song.artist), (b"TALB", song.album)):
        if value:
            frames += _frame(name, b"\x01" + _text(value))
    frames += _frame(b"COMM", b"\x01eng" + _text("") + b"\0\0" + _text(comment))
    if art:
        mime = b"image/png" if art.startswith(b"\x89PNG") else b"image/jpeg"
        frames += _frame(b"APIC", b"\0" + mime + b"\0\x03\0" + art)  # 3 = front cover
    size = len(frames)
    return b"ID3\x03\0\0" + bytes(size >> shift & 0x7F for shift in (21, 14, 7, 0)) + frames


def _safe(name):
    """This name without anything that file systems, including Windows servers, don't allow."""
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', "_", name).strip(" .")
    while len(name.encode()) > 200:
        name = name[:-1]
    return name


def _file_name(take):
    return _safe(f"{take.song.artist} - {take.song.title}{' (partial)' if take.partial else ''}") or "Recording"


def write_mp3(take, folder):
    """Encode one take and return its path. Raises OSError if it can't be written.

    It is written in the "partial" subfolder. A complete song then moves to its station's folder,
    and an incomplete one to its station's folder within "partial".
    """
    workshop = Path(folder) / PARTIAL
    workshop.mkdir(parents=True, exist_ok=True)
    folder = (workshop if take.partial else Path(folder)) / _safe(take.station)
    encoder = lameenc.Encoder()
    encoder.silence()
    encoder.set_in_sample_rate(RATE)
    encoder.set_channels(2)
    encoder.set_bit_rate(BITRATE)
    encoder.set_quality(3)
    samples = take.history.cut(take.start, take.end)
    # Small pieces, so encoding never holds up the thread that keeps the music playing.
    pieces = [bytes(encoder.encode(samples[i : i + RATE // 4].tobytes())) for i in range(0, len(samples), RATE // 4)]
    pieces.append(bytes(encoder.flush()))

    temp = workshop / f".{_file_name(take)}.part"
    try:
        with temp.open("wb") as file:
            file.write(id3(take.song, take.art, take.source) + b"".join(pieces))
            file.flush()
            os.fsync(file.fileno())  # network folders report problems only now
        folder.mkdir(exist_ok=True)
        for n in range(1, 1000):
            path = folder / f"{_file_name(take)}{f' ({n})' if n > 1 else ''}.mp3"
            if not path.exists():
                temp.rename(path)
                take.path = path
                if take.earlier and take.earlier.path and not take.partial:
                    take.earlier.path.unlink(missing_ok=True)  # the complete song includes it
                return path
        raise OSError("too many copies of this song")
    finally:
        temp.unlink(missing_ok=True)
