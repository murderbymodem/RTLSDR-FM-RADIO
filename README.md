# FM Radio

A desktop FM radio for [RTL-SDR](https://www.rtl-sdr.com/) dongles, made for listening to music.
It shows what's playing, with album art, and can record songs as tagged MP3s. It's built for the
RTL-SDR Blog V4 on KDE Plasma, and should work with other RTL-SDR dongles and Linux desktops.

![FM Radio playing a song, with album art, the signals around the station and the whole band](docs/playing.png)

- Stereo FM, with station names, genres and text from RDS
- Artist, title, album and cover art for the current song
- Song recording to MP3, starting from the beginning of the song even if you press record late
- Station scan, seek and ten presets
- Optional song recognition by sound, using Shazam
- A live spectrum and waterfall, and a view of the whole FM band
- Plasma's own colours, icons and title bar, light or dark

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

Click a signal in the spectrum to tune to it, or click or drag along the band at the bottom. You can
also scroll over the frequency. A scan fills in the band and lists the stations it finds.

The colours follow your Plasma colour scheme. To always use Breeze Light or Breeze Dark, choose it in
Settings.

To look around without a dongle, start it with `--demo` for four simulated stations.

![A station that isn't sending song information](docs/station.png)

## How it works

```
dongle ── radio signal ──► FM receiver ──► stereo audio ──► speakers, recorder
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
- Each station gets its own subfolder, such as `98.1 SKY FM`, or `98.1 FM` if it doesn't send a name.
- Songs you tuned in to late, or left early, go in the `partial` subfolder, also sorted by station.
- Volume and mute don't affect recordings, so you can record in silence.
- Stations announce songs a few seconds early or late, so a recording may include some talk or the
  edge of the next song. With Shazam, the start is much more precise.
- The folder can be a network share. Browse to it, or paste its address from Dolphin, such as
  `smb://server/music`. This needs KDE's `kio-fuse` package. If the share can't be reached, songs
  are saved in your music folder instead.

Recording broadcasts for yourself is allowed in many countries, but sharing them generally isn't.

<img src="docs/settings.png" alt="The settings window" width="474">

## Licence

FM Radio is under the [MIT licence](LICENSE). The AppImage also contains software under other
licences, including librtlsdr (GPL) and Qt (LGPL): see [THIRD-PARTY.md](packaging/THIRD-PARTY.md).
