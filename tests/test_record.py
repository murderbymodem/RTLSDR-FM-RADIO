import json
import shutil
import subprocess

import numpy as np
import pytest

from fmradio.audio import RATE
from fmradio.record import History, Recorder, Take, write_mp3
from fmradio.songs import Song

A, B = Song("A", "Band"), Song("B", "Band")


def filled(seconds, limit=600):
    history = History(limit)
    for i in range(seconds):
        history.append(np.full((RATE, 2), i / 1000, np.float32))
    return history


def play(history, seconds):
    history.append(np.zeros((round(seconds * RATE), 2), np.float32))


@pytest.fixture
def rec():
    takes = []
    recorder = Recorder(takes.append)
    recorder.takes = takes
    recorder.enabled = True
    recorder.history = filled(100)
    recorder.tune(recorder.history)
    return recorder


def span(take):
    return take.start / RATE, take.end / RATE, take.partial


def test_history_forgets_the_oldest_and_cuts_exactly():
    history = filled(20, limit=10)
    assert (history.start, history.position) == (10 * RATE, 20 * RATE)
    cut = history.cut(round(12.5 * RATE), round(14.25 * RATE))
    assert len(cut) == round(1.75 * RATE)
    assert cut[0, 0] == pytest.approx(0.012 * 0.85 * 32767, abs=1) and cut[-1, 0] == pytest.approx(0.014 * 0.85 * 32767, abs=1)
    assert history.latest(11) is None and history.latest(2)[0] == 18 * RATE


def test_song_between_two_announcements(rec):
    rec.heard(A, None, "", 40 * RATE)
    rec.heard(B, None, "", 98 * RATE)
    rec.tick()
    assert rec.takes == []  # its last seconds are still to come
    play(rec.history, 4)
    rec.tick()
    assert [span(t) for t in rec.takes] == [(35, 103, False)]


def test_song_already_playing_when_tuned_in_is_partial(rec):
    rec.heard(A, None, "")
    rec.heard(B, None, "", 90 * RATE)
    rec.tick()
    assert [span(t) for t in rec.takes] == [(0, 95, True)]


def test_song_followed_by_adverts_ends_soon_after_the_station_drops_it(rec):
    rec.heard(A, None, "", 10 * RATE)
    rec.off_air(70 * RATE)
    play(rec.history, 50)
    rec.tick()
    assert rec.takes == []
    play(rec.history, 20)
    rec.tick()
    assert [span(t) for t in rec.takes] == [(5, 90, False)]


def test_slogan_between_mentions_does_not_split_the_song(rec):
    rec.heard(A, None, "", 10 * RATE)
    rec.off_air(50 * RATE)
    rec.heard(A, None, "", 80 * RATE)
    play(rec.history, 100)
    rec.tick()
    assert rec.takes == []


def test_nothing_is_saved_unless_recording(rec):
    rec.enabled = False
    rec.heard(A, None, "", 10 * RATE)
    rec.heard(B, None, "", 60 * RATE)
    rec.leave()
    assert rec.takes == []


def test_stopping_saves_the_song_so_far_and_it_can_be_resumed(rec):
    rec.heard(A, None, "", 40 * RATE)
    rec.set_enabled(False)
    assert [span(t) for t in rec.takes] == [(35, 100, True)]
    rec.set_enabled(True)
    play(rec.history, 50)
    rec.heard(B, None, "", 140 * RATE)
    rec.tick()
    assert span(rec.takes[1]) == (35, 145, False)


def test_scraps_are_not_saved(rec):
    rec.heard(A, None, "", 95 * RATE)
    rec.leave()
    assert rec.takes == []


def test_exact_start_cannot_overlap_a_song_heard_later_than_it(rec):
    rec.heard(A, None, "", 10 * RATE, exact=True)
    play(rec.history, 60)
    rec.heard(B, None, "", 50 * RATE, exact=True)
    rec.tick()
    assert span(rec.takes[0]) == (9, 105, False)


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8cfc000000301010018dd8db0"
    "0000000049454e44ae426082"
)


def test_file_names(tmp_path):
    history = filled(1)
    names = [
        write_mp3(Take(Song(title, artist), None, "", history, 0, RATE, partial), tmp_path).name
        for title, artist, partial in (
            ("Halo", "Beyoncé", False), ("Halo", "Beyoncé", False), ("Halo", "Beyoncé", True),
            ("../../etc/x", "AC/DC", False), ("é" * 300, "Long", False),
        )
    ]
    assert names[:4] == [
        "Beyoncé - Halo.mp3", "Beyoncé - Halo (2).mp3", "Beyoncé - Halo (partial).mp3", "AC_DC - .._.._etc_x.mp3",
    ]
    assert sorted(p.name for p in tmp_path.rglob("*.*")) == sorted(names)
    assert [p.name for p in (tmp_path / "partial").iterdir()] == ["Beyoncé - Halo (partial).mp3"]


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="needs ffmpeg")
def test_another_program_reads_the_tags_cover_and_sound(tmp_path):
    history = History()
    t = np.arange(3 * RATE) / RATE
    history.append(np.column_stack([np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 1000 * t)]).astype(np.float32) * 0.5)
    song = Song("Déjà Vu", "Beyoncé & 椎名林檎", "B'Day")
    path = write_mp3(Take(song, PNG, "Recorded from WAAA 98.1 FM", history, 0, 3 * RATE, False), tmp_path)
    probe = ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path]
    result = subprocess.run(probe, capture_output=True, text=True, check=True)
    assert result.stderr == ""
    info = json.loads(result.stdout)
    tags = info["format"]["tags"]
    assert (tags["title"], tags["artist"], tags["album"]) == (song.title, song.artist, song.album)
    assert tags["comment"] == "Recorded from WAAA 98.1 FM"
    assert [s["codec_name"] for s in info["streams"]] == ["mp3", "png"]
    assert float(info["format"]["duration"]) == pytest.approx(3, abs=0.1)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a", "-f", "f32le", "-"], capture_output=True, check=True)
    sound = np.frombuffer(raw.stdout, "<f4").reshape(-1, 2)[RATE : 2 * RATE]
    assert [int(np.abs(np.fft.rfft(sound[:, c])).argmax()) for c in (0, 1)] == [440, 1000]
    assert abs(sound).max() == pytest.approx(0.5 * 0.85, abs=0.03)


def test_complete_song_replaces_the_part_saved_when_recording_was_paused(rec, tmp_path):
    rec.heard(A, None, "", 40 * RATE)
    rec.set_enabled(False)
    part = write_mp3(rec.takes[0], tmp_path)
    assert part == tmp_path / "partial" / "Band - A (partial).mp3"
    rec.set_enabled(True)
    play(rec.history, 50)
    rec.heard(B, None, "", 140 * RATE)
    rec.tick()
    assert write_mp3(rec.takes[1], tmp_path) == tmp_path / "Band - A.mp3"
    assert not part.exists()


def test_a_later_partial_never_deletes_an_earlier_file(rec, tmp_path):
    rec.heard(A, None, "")  # tuned in late, so it can't be complete
    rec.set_enabled(False)
    first = write_mp3(rec.takes[0], tmp_path)
    rec.set_enabled(True)
    play(rec.history, 50)
    rec.leave()
    second = write_mp3(rec.takes[1], tmp_path)
    assert first.exists() and second.exists() and first != second
    assert not list(tmp_path.glob("*.mp3"))


def test_songs_are_filed_by_station(tmp_path):
    history = filled(1)
    for station, partial in (("98.1 SKY FM", False), ("98.1 SKY FM", True), ("94.9 AC/DC..", False)):
        write_mp3(Take(A, None, "", history, 0, RATE, partial, station=station), tmp_path)
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.mp3")) == [
        "94.9 AC_DC/Band - A.mp3", "98.1 SKY FM/Band - A.mp3", "partial/98.1 SKY FM/Band - A (partial).mp3",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["94.9 AC_DC", "98.1 SKY FM", "partial"]
