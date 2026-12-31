import io
import wave

import numpy as np
import pytest

from fmradio import shazam
from fmradio.shazam import Heard
from fmradio.songs import Song

AUDIO = np.full((48_000, 2), [0.5, 0.0], np.float32)


def test_reads_an_answer(monkeypatch):
    sent = []
    track = {
        "title": "Halo", "subtitle": "Beyoncé", "images": {"coverart": "https://a/b.jpg"},
        "sections": [{"type": "SONG", "metadata": [{"title": "Album", "text": "I AM"}]}, {"type": "RELATED"}],
    }
    monkeypatch.setattr(shazam, "_ask", lambda wav: sent.append(wav) or {"track": track, "matches": [{"offset": 49.5}]})
    assert shazam.recognise(AUDIO) == Heard(Song("Halo", "Beyoncé", "I AM", "https://a/b.jpg"), 49.5)
    with wave.open(io.BytesIO(sent[0])) as f:
        assert (f.getframerate(), f.getnchannels(), f.getnframes()) == (48_000, 1, 48_000)
        assert np.frombuffer(f.readframes(1), "<i2")[0] == pytest.approx(8191, abs=1)


def test_no_match(monkeypatch):
    monkeypatch.setattr(shazam, "_ask", lambda wav: {"matches": []})
    assert shazam.recognise(AUDIO) is None


def test_any_client_trouble_is_an_oserror(monkeypatch):
    monkeypatch.setattr(shazam, "_ask", lambda wav: {"track": {"unexpected": 1}})
    with pytest.raises(OSError):
        shazam.recognise(AUDIO)
