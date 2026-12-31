"""Work out the song from RDS text, then confirm it and find artwork online.

The text alone is ambiguous ("Artist - Title" or "Title - Artist"? slogan or
song?), so a guess only counts once it matches a real track in a music catalogue.
"""

import difflib
import json
import re
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass

DEEZER_URL = "https://api.deezer.com/search"
TIMEOUT = 10


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    album: str = ""
    art_url: str = ""


_LEAD_IN = re.compile(
    r"^\s*(now playing|now on air|on air( now)?|you'?re listening to|currently playing|playing)\b\s*[:\-]?\s*",
    re.I,
)
_TAIL = re.compile(r"\s+on\s+([\w'’&.]+\s+){0,3}(\d{2,3}[.,]\d|[KW][A-Z]{2,3}\b).*$", re.I)


def guesses(text, title="", artist=""):
    """Possible (title, artist) readings, best first. RT+ tags beat parsing."""
    if title and artist:
        return [(title, artist)]
    text = _TAIL.sub("", _LEAD_IN.sub("", text)).strip()
    found = []
    by = re.split(r"\s+by\s+", text, flags=re.I)
    if len(by) == 2:
        found.append((by[0], by[1]))
    parts = [p.strip() for p in re.split(r"\s+[-–—/|~*]\s+", text) if p.strip()]
    if len(parts) >= 2:
        found += [(parts[1], parts[0]), (parts[0], parts[1])]
    return [(t.strip(" \"'"), a.strip(" \"'")) for t, a in found]


def _normalise(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[(\[].*?([)\]]|$)", " ", s)
    s = re.sub(r"\b(feat|ft|featuring|with)\b.*", " ", s)
    s = s.replace("&", " and ").replace("'", "")
    return " ".join(re.findall(r"[a-z0-9]+", s))


def _similarity(heard, listed):
    a, b = _normalise(heard), _normalise(listed)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    # Radio text is cut at 64 characters, and credits often list extra artists.
    short, long = sorted((a, b), key=len)
    if len(short) >= 4 and (long.startswith(short + " ") or f" {short} " in f" {long} "):
        return 0.9
    if len(short) >= 8 and long.startswith(short):
        return 0.9
    return difflib.SequenceMatcher(None, a, b).ratio()


def _tidy(title):
    """Drop catalogue notes: "Dreams (2004 Remaster)" -> "Dreams"."""
    note = r"\s*[(\[][^()\[\]]*\b(feat|ft|edit|remaster(ed)?|version|mono|stereo)\b[^()\[\]]*[)\]]"
    return re.sub(note, "", title, flags=re.I).strip() or title


def best_match(pairs, tracks):
    """The Deezer track that fits a guess in both title and artist, or None."""
    best, best_score = None, 0.0
    for title, artist in pairs:
        for track in tracks:
            t = _similarity(title, track["title"])
            a = _similarity(artist, track["artist"]["name"])
            if t < 0.8 or a < 0.75:
                continue
            score = t + a
            names = f"{track['title']} {track['artist']['name']} {track['album']['title']}"
            if re.search(r"karaoke|tribute|made famous|in the style of", names, re.I):
                score -= 1
            if score > best_score:
                best, best_score = track, score
    if best is None:
        return None
    title, album = _tidy(best["title"]), _tidy(best["album"]["title"])
    return Song(
        title=title,
        artist=best["artist"]["name"],
        album="" if album == title else album,
        art_url=best["album"].get("cover_big") or "",
    )


def _get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "fm-radio/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def _search(title, artist):
    query = urllib.parse.urlencode({"q": f"{_normalise(artist)} {_normalise(title)}", "limit": 15})
    return json.loads(_get(f"{DEEZER_URL}?{query}"))["data"]


def identify(text, title="", artist=""):
    """Look up what the station says is playing. None if it isn't recognisably a song.

    Raises OSError if the lookup failed and the station sent no tags to fall back on.
    """
    pairs = guesses(text, title, artist)
    # Both orders of "A - B" make the same search, so ask once and test both.
    queries = {frozenset(map(_normalise, pair)): pair for pair in pairs}
    try:
        for key, pair in queries.items():
            if "" not in key and (song := best_match(pairs, _search(*pair))):
                return song
    except (OSError, ValueError, KeyError, TypeError) as error:  # Deezer reports quota errors as JSON
        if not (title and artist):
            raise OSError("song lookup unavailable") from error
    # Tags are the station's own statement of artist and title; trust them without artwork.
    return Song(title, artist) if title and artist else None


def fetch_art(url):
    return _get(url)
