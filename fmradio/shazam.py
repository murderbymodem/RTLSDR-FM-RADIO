"""Optional: name a song by its sound, for stations that don't send song information.

Uses the unofficial `shazamio` client, which sends an audio fingerprint, not the
recording. Shazam has no public API, so this may stop working without notice.
"""

import asyncio
import importlib.util
import io
import wave
from dataclasses import dataclass

import numpy as np

from .audio import RATE
from .songs import Song

SECONDS = 12  # what one fingerprint covers
# Wrong answers tend to need the audio "stretched" to fit; shazamio's own measurements
# put most of them beyond this and nearly all right answers within it.
MAX_SKEW = 1e-3


@dataclass(frozen=True)
class Heard:
    song: Song
    offset: float  # seconds into the song at which the audio began


def available():
    return importlib.util.find_spec("shazamio") is not None


def _wav(audio):
    mono = np.clip(audio.mean(axis=1), -1, 1)
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((mono * 32767).astype("<i2").tobytes())
    return out.getvalue()


def _ask(wav):
    from shazamio import Shazam

    async def ask():
        async with Shazam() as client:
            return await client.recognize(wav, max_skew=MAX_SKEW)

    return asyncio.run(ask())


def recognise(audio):
    """What is playing in these (n, 2) samples, or None. Raises OSError if Shazam can't be used."""
    try:
        answer = _ask(_wav(audio))
        track = answer.get("track")
        if not track:
            return None
        details = {
            item.get("title"): item.get("text", "")
            for section in track.get("sections", [])
            for item in section.get("metadata", [])
        }
        album = details.get("Album", "")
        title = track["title"]
        art = track.get("images", {}).get("coverart", "")
        song = Song(title, track["subtitle"], "" if album == title else album, art)
        return Heard(song, float(answer["matches"][0]["offset"]))
    except Exception as error:  # third-party client of an undocumented service: anything can change
        raise OSError(f"Shazam lookup failed: {error}") from error
