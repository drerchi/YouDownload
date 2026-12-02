# YouDownload

A friendly YouTube downloader for **single videos, bulk lists, and whole
playlists**, as **MP4 (any quality)** or **MP3 (any bitrate)**. It wraps the
battle-tested [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) engine and `ffmpeg`,
and gives you both a **command-line tool** and a **desktop GUI**.

> Use it for content you own, Creative-Commons / public-domain videos, or
> material you have permission to download. Mass-downloading copyrighted
> content can violate YouTube's Terms of Service — that's on you.

---

## How it works (the short version)

YouTube doesn't hand over a file — it streams. For 1080p and up, video and
audio are **separate** tracks, so the tool downloads both and **muxes** them
with ffmpeg. For MP3 it grabs the best audio track and **transcodes** it.
Playlists are a listing of video IDs the tool loops over; "bulk" is the same
loop over a list of URLs you supply. Stream URLs are signature-protected by
YouTube's player JavaScript; `yt-dlp` solves that for us (and gets updated when
YouTube changes it — so keep it current).

```
page/API  →  pick streams  →  decipher signature  →  download  →  ffmpeg mux/transcode
```

---

## Setup

1. Install Python 3.9+ (3.11 recommended).
2. Double-click **`setup.bat`** (installs `yt-dlp`, and `ffmpeg` via winget).
   - Or manually: `python -m pip install -U -r requirements.txt`
     and install ffmpeg (`winget install Gyan.FFmpeg`).
   - YouDownload **auto-detects** ffmpeg even if it isn't on PATH.

## Use it — Web UI (browser) 🌐

A webpage with URL input and **quality / format selectors**, backed by a tiny
local server (the browser can't run yt-dlp, so the server does the work).

```bash
python -m webapp.server      # or double-click run_web.bat
```
Then open **http://localhost:8000**, paste URL(s), pick **MP4 + quality** or
**MP3 + bitrate**, and click Download. Live progress streams in; the finished
file (or a zip, for playlists/bulk) downloads to your browser.

**Hosted page:** the same UI is published via GitHub Pages at
**https://drerchi.github.io/YouDownload/** — it connects to the local server you
run with the command above (browsers allow `https://…github.io` to reach
`http://localhost`). Nothing leaves your machine; the engine is 100% local.

## Use it — Desktop GUI

Double-click **`YouDownload.pyw`** (or run `python -m youdownload.gui`).
Paste URLs (one per line), choose **MP4 + quality** or **MP3 + bitrate**, pick a
folder, click **Download**. Playlists expand automatically.

## Use it — Command line

```bash
# Single video at 1080p MP4 (default)
python -m youdownload "https://youtu.be/VIDEO_ID"

# Best available quality
python -m youdownload -q best "URL"

# A whole playlist as 320 kbps MP3
python -m youdownload -f mp3 --bitrate 320 "PLAYLIST_URL"

# Bulk: many URLs from a file, at 720p, into a chosen folder
python -m youdownload -q 720 -o "D:/Videos" --batch urls.txt

# Only items 1-10 and 15 of a playlist
python -m youdownload --items "1-10,15" "PLAYLIST_URL"

# Skip anything already downloaded (resumable bulk jobs)
python -m youdownload --archive done.txt --batch urls.txt
```

### Options

| Option | Meaning |
|---|---|
| `-f, --format` | `mp4` (default) or `mp3` |
| `-q, --quality` | `best, 2160, 1440, 1080, 720, 480, 360, 240` (MP4 max height) |
| `--bitrate` | MP3 kbps: `320, 256, 192, 128, 96` |
| `-o, --output` | Destination folder (default `./downloads`) |
| `--batch FILE` | Read URLs from a text file (one per line, `#` = comment) |
| `--no-playlist` | Grab only the single video even if the URL is in a playlist |
| `--items SPEC` | Playlist items, e.g. `1-10,15` |
| `--jobs N` | Parallel DASH fragment downloads per video (default 4) |
| `--limit-rate` | Cap bandwidth, e.g. `2M`, `500K` |
| `--archive FILE` | Record completed downloads and skip them next run |
| `--thumbnail` | Embed the thumbnail |
| `--subs --sub-langs en,es` | Embed subtitles |
| `--cookies-from chrome` | Use your browser login (age-restricted / members content you can access) |

## Project layout

```
YouDownload/
├─ youdownload/          # the engine (shared by all front-ends)
│  ├─ core.py            # option → yt-dlp format selectors, ffmpeg auto-detect
│  ├─ cli.py             # command-line interface
│  ├─ gui.py             # Tkinter desktop app
│  └─ __main__.py
├─ webapp/               # web front-end
│  ├─ server.py          # Flask server + JSON/SSE API
│  └─ static/            # index.html, style.css, app.js
├─ docs/                 # GitHub Pages copy of the web UI
├─ YouDownload.pyw       # double-click desktop-GUI launcher
├─ run_web.bat           # double-click web-UI launcher
├─ setup.bat
├─ requirements.txt
└─ README.md
```

## Keeping it working

YouTube changes its player often. If downloads start failing, update the engine:

```bash
python -m pip install -U yt-dlp
```
