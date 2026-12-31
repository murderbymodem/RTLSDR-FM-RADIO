import json

import pytest

from fmradio import songs
from fmradio.songs import Song, best_match, guesses, identify


def item(title, artist, album="Album"):
    return {"title": title, "artist": {"name": artist}, "album": {"title": album, "cover_big": "https://d/x.jpg"}}


@pytest.fixture
def catalogue(monkeypatch):
    results, searches = [], []

    def get(url):
        searches.append(url)
        return json.dumps({"data": results}).encode()

    monkeypatch.setattr(songs, "_get", get)
    return results, searches


@pytest.mark.parametrize(
    "text",
    [
        "Daft Punk - Get Lucky",
        "Get Lucky - Daft Punk",
        "Now playing: Get Lucky by Daft Punk",
        "Now Playing Daft Punk - Get Lucky on 98.1 The Rock",
        "DAFT PUNK / GET LUCKY / RANDOM ACCESS MEMORIES",
    ],
)
def test_reads_common_layouts(catalogue, text):
    results, searches = catalogue
    results += [item("Lucky", "Someone Else"), item("Get Lucky (feat. Pharrell)", "Daft Punk, Pharrell Williams")]
    song = identify(text)
    assert song.artist.startswith("Daft Punk")
    assert song.art_url == "https://d/x.jpg"
    assert len(searches) == 1


@pytest.mark.parametrize("text", ["Your home for classic rock", "Morning Show - Weekdays at 6", "", "Stand by for news"])
def test_slogans_are_not_songs(catalogue, text):
    catalogue[0].append(item("Classic Rock Medley", "The Covers"))
    assert identify(text) is None


def test_tags_stand_alone_without_a_match(catalogue):
    assert identify("whatever", "Local Demo", "Garage Band") == Song("Local Demo", "Garage Band")


def test_same_title_by_another_artist_is_rejected():
    assert best_match([("Hello", "Adele")], [item("Hello", "Lionel Richie")]) is None


def test_prefers_original_over_karaoke():
    found = best_match([("Hello", "Adele")], [item("Hello", "Adele", "Karaoke Hits"), item("Hello", "Adele", "25")])
    assert found.album == "25"


def test_text_cut_at_64_characters():
    found = best_match(
        [("Total Eclipse of the He", "Bonnie Tyler")], [item("Total Eclipse of the Heart", "Bonnie Tyler")]
    )
    assert found is not None


def test_tail_is_only_removed_when_it_names_a_station():
    assert ("Knockin' on Heaven's Door", "Bob Dylan") in guesses("Bob Dylan - Knockin' on Heaven's Door")


def test_catalogue_notes_and_repeated_album_are_dropped():
    found = best_match([("Dreams", "Fleetwood Mac")], [item("Dreams (2004 Remaster)", "Fleetwood Mac", "Dreams")])
    assert (found.title, found.album) == ("Dreams", "")
    found = best_match([("Hurt", "Johnny Cash")], [item("(I Hurt) Hurt", "Johnny Cash")])
    assert found.title == "(I Hurt) Hurt"


@pytest.mark.parametrize("reply", [None, b"<html>", b'{"error": {"code": 4, "message": "Quota limit exceeded"}}'])
def test_failed_lookup_raises_unless_tagged(monkeypatch, reply):
    def get(url):
        if reply is None:
            raise OSError("offline")
        return reply

    monkeypatch.setattr(songs, "_get", get)
    with pytest.raises(OSError):
        identify("Daft Punk - Get Lucky")
    assert identify("x", "Get Lucky", "Daft Punk") == Song("Get Lucky", "Daft Punk")
