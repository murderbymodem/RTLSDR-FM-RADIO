# FM Radio

A desktop FM radio for [RTL-SDR](https://www.rtl-sdr.com/) dongles, made for listening to music.
It shows what's playing, with album art, and can record songs as tagged MP3s. It's built for the
RTL-SDR Blog V4 on KDE Plasma, and should work with other RTL-SDR dongles and Linux desktops.

![FM Radio playing a song, with album art, a spectrum analyser and presets](docs/playing.png)

- Stereo FM, with station names, genres and text from RDS
- Artist, title, album and cover art for the current song
- Song recording to MP3, starting from the beginning of the song even if you press record late
- Station scan, seek and ten presets
- Optional song recognition by sound, using Shazam
- A window that scales up to fill a second monitor

## Install

1. Download the AppImage from the [latest release](https://github.com/murderbymodem/RTLSDR-FM-RADIO/releases/latest).
2. Make it executable: in Dolphin, right-click it, choose Properties, then Permissions, and allow
   executing it as a program.
3. Plug in your dongle and double-click the AppImage.

To put it in your application menu, open **Settings** and press **Add to application menu**. This
also gives the window its icon on Wayland.

The AppImage is for 64-bit Intel and AMD computers with glibc 2.34 or newer, such as Ubuntu 22.04,
Debian 12, Fedora 35 or anything more recent. It includes its own dongle driver.

### If the dongle isn't found

- **Close other radio programs.** Only one, such as SDR++ or `rtl_fm`, can use the dongle at a time.
- **"This user isn't allowed to open it"** means Linux needs a rule that gives you access. Your
  distribution's `rtl-sdr` package normally includes one. Install it, then replug the dongle.
- **"The dongle stopped responding"**: try another USB port, without a hub or extension cable.

## Using it

| Key | Action |
|---|---|
| Left / Right | Tune one channel |
| Shift + Left / Right | Seek to the next station |
| Up / Down | Volume |
| F, or click the frequency | Type a frequency: 9 8 1 for 98.1 |
| 1 to 9, 0 | Presets |
| M | Mute |
| R | Start or stop recording songs |
| Ctrl + Q | Quit |

Click or drag on the dial to tune. After a scan, small marks on it show the stations found, and
triangles show your presets. Drag any bare metal to move the window.

To look around without a dongle, start it with `--demo` for four simulated stations.

![A station that isn't sending song information](docs/station.png)

## How it works

```
dongle ── radio signal ──► FM receiver ──► stereo audio ──► speakers, analyser, recorder
                               │
                               └──► RDS data ──► station and song text ──► Deezer ──► cover art
```

**Reception.** The dongle sends about 1.1 million samples a second of raw radio signal. The app
picks out one station, demodulates it and separates left and right, all in Python with NumPy. It
tunes slightly to one side of the station, to avoid the noise these dongles have at their centre.

**Station and song names.** Most stations send a slow data signal, RDS, alongside the music. It
carries the station's name and genre, and often the artist and title.

**Song details.** RDS has no pictures, and its text mixes songs with slogans and adverts. The app
searches Deezer for what the text says. If it matches a real song, you see the proper title,
album and cover.

**Shazam.** Some stations never name their songs. If you turn on Shazam in Settings, the app
identifies those by sound, about once a minute. It's off by default. Shazam has no public API, so
this relies on the unofficial [shazamio](https://github.com/shazamio/ShazamIO) and may stop working.

### What it sends

- **Deezer:** the artist and title from the station's text, and requests for cover images.
- **Shazam, only if turned on:** a fingerprint of a few seconds of the broadcast. Its covers come
  from Apple's servers.

## Recording songs

Press the red button, and each song the app identifies is saved as an MP3 with its title, artist,
album and cover. The last ten minutes are always in memory, so pressing it partway through a song
still saves it from the start.

- Recordings go to `FM Radio` in your music folder. You can change this in Settings.
- Complete songs go in that folder. Songs you tuned in to late, or left early, go in its `partial`
  subfolder.
- Stations announce songs a few seconds early or late, so a recording may include some talk or the
  edge of the next song. With Shazam, the start is much more precise.
- The folder can be a network share. Browse to it, or paste its address from Dolphin, such as
  `smb://server/music`. This needs KDE's `kio-fuse` package. If the share can't be reached, songs
  are saved in your music folder instead.

Recording broadcasts for yourself is allowed in many countries, but sharing them generally isn't.

![The settings window](docs/settings.png)

## Run from source

You need Python 3.10 or newer and `librtlsdr`, which comes with `rtl_fm`.

```bash
git clone https://github.com/murderbymodem/RTLSDR-FM-RADIO.git
cd RTLSDR-FM-RADIO
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/fmradio
```

Run the tests with `.venv/bin/python -m pytest`. They use a simulated dongle, so you don't need a
real one. `packaging/build-appimage.sh` builds the AppImage into `dist`.

## Licence

FM Radio is under the [MIT licence](LICENSE). The AppImage also contains software under other
licences, including librtlsdr (GPL) and Qt (LGPL): see [THIRD-PARTY.md](packaging/THIRD-PARTY.md).
