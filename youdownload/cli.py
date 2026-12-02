"""Command-line interface for YouDownload.

Examples
--------
# Single video, 1080p mp4
python -m youdownload "https://youtu.be/VIDEO"

# A whole playlist as mp3 at 320 kbps
python -m youdownload -f mp3 --bitrate 320 "https://youtube.com/playlist?list=..."

# Bulk: many URLs from a text file (one per line), 720p
python -m youdownload -q 720 --batch urls.txt

# Only items 1-10 of a playlist, into a chosen folder
python -m youdownload --items 1-10 -o "D:/Videos" "PLAYLIST_URL"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import (
    DownloadOptions,
    download,
    download_many,
    ffmpeg_available,
    QUALITY_CHOICES,
    FORMAT_CHOICES,
    AUDIO_BITRATES,
)


def _make_progress_printer():
    last_line = {"len": 0}

    def hook(d):
        status = d.get("status")
        if status == "downloading":
            pct = d.get("_percent_str", "").strip()
            speed = d.get("_speed_str", "").strip()
            eta = d.get("_eta_str", "").strip()
            name = Path(d.get("filename", "")).name
            line = f"  ↓ {name[:48]:<48} {pct:>7} {speed:>11} ETA {eta}"
            sys.stdout.write("\r" + line + " " * max(0, last_line["len"] - len(line)))
            sys.stdout.flush()
            last_line["len"] = len(line)
        elif status == "finished":
            name = Path(d.get("filename", "")).name
            sys.stdout.write("\r" + " " * last_line["len"] + "\r")
            print(f"  ✓ downloaded, post-processing: {name}")
            last_line["len"] = 0

    return hook


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="youdownload",
        description="Download YouTube videos/playlists as MP4 or MP3 (built on yt-dlp).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("urls", nargs="*", help="One or more video/playlist URLs.")
    p.add_argument("-f", "--format", dest="fmt", choices=FORMAT_CHOICES, default="mp4",
                   help="Output format (default: mp4).")
    p.add_argument("-q", "--quality", choices=QUALITY_CHOICES, default="1080",
                   help="Max video height for mp4 (default: 1080). Ignored for mp3.")
    p.add_argument("--bitrate", choices=AUDIO_BITRATES, default="192",
                   help="MP3 bitrate in kbps (default: 192).")
    p.add_argument("-o", "--output", default="downloads",
                   help="Destination folder (default: ./downloads).")
    p.add_argument("--batch", metavar="FILE",
                   help="Read URLs from a text file, one per line (# = comment).")
    p.add_argument("--no-playlist", action="store_true",
                   help="If a URL is part of a playlist, grab only that single video.")
    p.add_argument("--items", metavar="SPEC",
                   help="Playlist items to fetch, e.g. '1-10,15' (default: all).")
    p.add_argument("--jobs", type=int, default=4,
                   help="Parallel DASH fragment downloads per video (default: 4).")
    p.add_argument("--limit-rate", metavar="RATE",
                   help="Cap bandwidth, e.g. 2M or 500K.")
    p.add_argument("--archive", metavar="FILE",
                   help="Record completed downloads here and skip them next time.")
    p.add_argument("--thumbnail", action="store_true", help="Embed thumbnail.")
    p.add_argument("--subs", action="store_true", help="Embed subtitles.")
    p.add_argument("--sub-langs", default="en", help="Subtitle languages (default: en).")
    p.add_argument("--cookies-from", metavar="BROWSER",
                   help="Use your login cookies from a browser (chrome/edge/firefox/...). "
                        "Needed for age-restricted or members-only content you can access.")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    urls = list(args.urls)
    if args.batch:
        batch_path = Path(args.batch)
        if not batch_path.exists():
            print(f"Batch file not found: {batch_path}", file=sys.stderr)
            return 2
        urls.extend(batch_path.read_text(encoding="utf-8").splitlines())

    urls = [u.strip() for u in urls if u.strip() and not u.strip().startswith("#")]
    if not urls:
        print("No URLs given. Pass URLs on the command line or use --batch FILE.\n", file=sys.stderr)
        build_parser().print_help(sys.stderr)
        return 2

    if args.fmt == "mp3" and not ffmpeg_available():
        print("ERROR: MP3 output needs ffmpeg, which isn't on your PATH.", file=sys.stderr)
        print("Install it (Windows): winget install Gyan.FFmpeg", file=sys.stderr)
        return 3
    if args.fmt == "mp4" and not ffmpeg_available():
        print("WARNING: ffmpeg not found — 1080p+ can't be merged; falling back to <=720p "
              "progressive streams where needed.\n", file=sys.stderr)

    opts = DownloadOptions(
        fmt=args.fmt,
        quality=args.quality,
        audio_bitrate=args.bitrate,
        output_dir=args.output,
        playlist=not args.no_playlist,
        playlist_items=args.items,
        concurrent_fragments=args.jobs,
        rate_limit=args.limit_rate,
        archive_file=args.archive,
        write_thumbnail=args.thumbnail,
        write_subtitles=args.subs,
        subtitle_langs=args.sub_langs,
        cookies_from_browser=args.cookies_from,
    )

    hook = _make_progress_printer()
    print(f"YouDownload — {args.fmt.upper()}"
          + (f" @ {args.quality}p" if args.fmt == "mp4" and args.quality != "best"
             else (" @ best" if args.fmt == "mp4" else f" @ {args.bitrate}kbps"))
          + f"  →  {args.output}\n")

    ok = 0
    fail = 0

    def report(res):
        nonlocal ok, fail
        if res.ok:
            ok += 1
            print(f"[OK]   {res.title}")
        else:
            fail += 1
            print(f"[FAIL] {res.url}\n       {res.error}")

    download_many(urls, opts, progress_hook=hook, on_item_done=report)

    print(f"\nDone. {ok} succeeded, {fail} failed.")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
