# FM Radio

A desktop FM radio for RTL-SDR dongles, including the RTL-SDR Blog V4. It shows the
station's name and the current song, with album art.

## Run it

You need Python 3.10 or newer and librtlsdr. If `rtl_fm` works, you already have librtlsdr.

    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/fmradio

To try it without a dongle, on four made-up stations, run `.venv/bin/fmradio --demo`.

Close `rtl_fm` and SDR++ first: only one program can use the dongle at a time.

## Keys

| Key | Action |
|---|---|
| Left / Right | Tune one channel |
| Shift + Left / Right | Seek to the next station |
| Up / Down | Volume |
| F, or click the frequency | Type a frequency: 9 8 1 for 98.1 |
| 1 to 9, 0 | Presets |
| M | Mute |
| R | Start or stop recording songs |

## Where song information comes from

Many stations send text (RDS) alongside the audio. The app reads the artist and title from
it, then searches Deezer to confirm the song and fetch the cover. That sends the artist and
title to Deezer. Stations that send no song text show only their name or frequency.

### Shazam (optional)

For those stations, the app can identify songs by sound. It's off until you turn it on in
Settings.

It listens only when the station isn't naming songs itself, about once a minute, and sends
Shazam a fingerprint of the audio. Shazam has no public API, so this uses the unofficial
shazamio package and may stop working.

## Application menu and icon

    .venv/bin/fmradio --install-launcher

adds FM Radio to your application menu, with its icon. On Wayland this is also what gives the
window its icon in the taskbar. It writes `applications/fmradio.desktop` and an icon under
`~/.local/share`. Run it again if you move or replace the folder the radio is installed in.

## Recording songs

Press the red button and every song the app identifies is saved as an MP3 with its title,
artist, album and cover, in `Music/FM Radio` (change this in Settings). The radio remembers
the last ten minutes, so pressing it partway through a song still saves it from the start.

- The folder can be a network share: browse to it as you would in Dolphin, or paste its address
  (`smb://server/share/folder`) into Settings. This needs KDE's `kio-fuse` package. If the share
  can't be reached when a song ends, the song is saved in `Music/FM Radio` instead.
- Songs go in the main folder only when complete. Files in the `partial` subfolder are missing some of the song: you tuned in after it began, or
  retuned or stopped recording before it ended.
- With RDS, songs are cut where the station changes its text, with a few seconds to spare
  either side, so expect some talk or the edge of the next song. Shazam finds the start exactly.

Recording broadcasts for yourself is allowed in many countries, but sharing them generally isn't.

## Tests

    .venv/bin/pip install '.[test]'
    .venv/bin/python -m pytest
