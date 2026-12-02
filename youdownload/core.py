"""Core download engine for YouDownload.

Everything funnels through yt-dlp. This module's only job is to translate
friendly options (mp3 vs mp4, a target quality, a destination folder) into the
yt-dlp format selectors and post-processors described in the README, and to
offer a small, stable Python API that both the CLI and the GUI call.
"""
from __future__ import annotations

import glob
import os
import shutil
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional

try:
    import yt_dlp
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "yt-dlp is not installed. Run:  python -m pip install -U yt-dlp"
    ) from exc


# ---------------------------------------------------------------------------
# Choices exposed to the UI layers
# ---------------------------------------------------------------------------

# "best" means "no ceiling"; the numbers are a max height in pixels.
QUALITY_CHOICES = ["best", "2160", "1440", "1080", "720", "480", "360", "240"]
FORMAT_CHOICES = ["mp4", "mp3"]

# MP3 bitrates offered when format == "mp3"
AUDIO_BITRATES = ["320", "256", "192", "128", "96"]


def find_ffmpeg() -> Optional[str]:
    """Locate ffmpeg's directory even when it isn't on PATH.

    Checks PATH first, then common per-user install locations (winget's
    Gyan.FFmpeg package, Chocolatey, Scoop). Returns the *folder* containing
    ffmpeg.exe (what yt-dlp's ``ffmpeg_location`` wants), or None.
    """
    on_path = shutil.which("ffmpeg")
    if on_path:
        return os.path.dirname(on_path)

    local = os.environ.get("LOCALAPPDATA", "")
    home = os.path.expanduser("~")
    patterns = [
        os.path.join(local, "Microsoft", "WinGet", "Packages",
                     "Gyan.FFmpeg*", "**", "bin", "ffmpeg.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Packages",
                     "BtbN.FFmpeg*", "**", "bin", "ffmpeg.exe"),
        os.path.join(home, "scoop", "apps", "ffmpeg", "**", "bin", "ffmpeg.exe"),
        r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ]
    for pat in patterns:
        for match in glob.glob(pat, recursive=True):
            if os.path.isfile(match):
                return os.path.dirname(match)
    return None


def ffmpeg_available() -> bool:
    """True if ffmpeg can be found. Needed for 1080p+ muxing and for MP3."""
    return find_ffmpeg() is not None


# ---------------------------------------------------------------------------
# Options & results
# ---------------------------------------------------------------------------

@dataclass
class DownloadOptions:
    fmt: str = "mp4"                 # "mp4" or "mp3"
    quality: str = "1080"           # one of QUALITY_CHOICES (ignored for mp3)
    audio_bitrate: str = "192"      # kbps, used only for mp3
    output_dir: str = "downloads"
    # yt-dlp output template. %(title)s etc. For playlists we prefix a folder.
    filename_template: str = "%(title)s [%(id)s].%(ext)s"
    playlist: bool = True           # follow playlists when a playlist URL is given
    playlist_items: Optional[str] = None  # e.g. "1-10,15" ; None = all
    concurrent_fragments: int = 4   # parallel DASH fragment downloads
    rate_limit: Optional[str] = None  # e.g. "2M" to cap bandwidth
    archive_file: Optional[str] = None  # path to a download-archive to skip dupes
    write_thumbnail: bool = False
    write_subtitles: bool = False
    subtitle_langs: str = "en"
    cookies_from_browser: Optional[str] = None  # "chrome", "edge", "firefox"...
    extra_opts: dict = field(default_factory=dict)


@dataclass
class DownloadResult:
    url: str
    ok: bool
    title: Optional[str] = None
    filepath: Optional[str] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Format-selector construction (the heart of "quality" handling)
# ---------------------------------------------------------------------------

def _build_format_selector(opts: DownloadOptions) -> str:
    """Translate (fmt, quality) into a yt-dlp -f expression.

    For MP4 at a capped height Q we ask for the best video <= Q plus the best
    audio, and fall back gracefully to a single combined stream if a merge
    isn't possible. For MP3 we only need the best audio; transcoding happens in
    a post-processor, so the selector is simply bestaudio.
    """
    if opts.fmt == "mp3":
        return "bestaudio/best"

    # mp4
    if opts.quality == "best":
        height_clause = ""
    else:
        height_clause = f"[height<=?{opts.quality}]"

    # Prefer mp4/m4a so muxing is clean; fall back to any codec, then to a
    # single progressive stream if separate tracks aren't available.
    return (
        f"bestvideo{height_clause}[ext=mp4]+bestaudio[ext=m4a]/"
        f"bestvideo{height_clause}+bestaudio/"
        f"best{height_clause}[ext=mp4]/"
        f"best{height_clause}/best"
    )


def _build_postprocessors(opts: DownloadOptions) -> list:
    pps: list = []
    if opts.fmt == "mp3":
        pps.append({
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": opts.audio_bitrate,
        })
    else:
        # Guarantee a .mp4 container after muxing video+audio.
        pps.append({"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"})
    if opts.write_thumbnail:
        pps.append({"key": "EmbedThumbnail"})
    if opts.write_subtitles:
        pps.append({"key": "FFmpegEmbedSubtitle"})
    return pps


def _build_ydl_opts(opts: DownloadOptions, progress_hook: Optional[Callable]) -> dict:
    os.makedirs(opts.output_dir, exist_ok=True)

    # Put playlist items into a subfolder named after the playlist, while
    # leaving single videos directly in output_dir. yt-dlp's conditional
    # template "%(playlist_title&{}/|)s" renders "<name>/" when the video is
    # part of a playlist and "" otherwise ({} is replaced by the field value).
    outtmpl = {
        "default": os.path.join(
            opts.output_dir,
            "%(playlist_title&{}/|)s" + opts.filename_template,
        ),
    }

    ydl: dict = {
        "format": _build_format_selector(opts),
        "outtmpl": outtmpl,
        "postprocessors": _build_postprocessors(opts),
        "noplaylist": not opts.playlist,
        "concurrent_fragment_downloads": max(1, opts.concurrent_fragments),
        "ignoreerrors": True,          # keep going through a bad item in bulk
        "retries": 5,
        "fragment_retries": 5,
        "restrictfilenames": False,
        "windowsfilenames": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }

    ffmpeg_dir = find_ffmpeg()
    if ffmpeg_dir:
        ydl["ffmpeg_location"] = ffmpeg_dir
    if opts.fmt == "mp4":
        ydl["merge_output_format"] = "mp4"
    if opts.playlist_items:
        ydl["playlist_items"] = opts.playlist_items
    if opts.rate_limit:
        ydl["ratelimit"] = _parse_rate(opts.rate_limit)
    if opts.archive_file:
        ydl["download_archive"] = opts.archive_file
    if opts.write_thumbnail:
        ydl["writethumbnail"] = True
    if opts.write_subtitles:
        ydl["writesubtitles"] = True
        ydl["subtitleslangs"] = [s.strip() for s in opts.subtitle_langs.split(",")]
    if opts.cookies_from_browser:
        ydl["cookiesfrombrowser"] = (opts.cookies_from_browser,)
    if progress_hook:
        ydl["progress_hooks"] = [progress_hook]

    ydl.update(opts.extra_opts or {})
    return ydl


def _parse_rate(text: str) -> int:
    text = text.strip().upper()
    mult = 1
    if text.endswith("K"):
        mult, text = 1024, text[:-1]
    elif text.endswith("M"):
        mult, text = 1024 * 1024, text[:-1]
    elif text.endswith("G"):
        mult, text = 1024 * 1024 * 1024, text[:-1]
    return int(float(text) * mult)


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------

def probe(url: str, cookies_from_browser: Optional[str] = None) -> dict:
    """Return metadata for a URL without downloading (title, formats, entries)."""
    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    if cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser,)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=False)


def download(
    url: str,
    opts: Optional[DownloadOptions] = None,
    progress_hook: Optional[Callable] = None,
) -> DownloadResult:
    """Download a single URL (which may itself be a playlist)."""
    opts = opts or DownloadOptions()

    if (opts.fmt == "mp3" or opts.quality not in ("360", "240", "best")) and not ffmpeg_available():
        # mp3 always needs ffmpeg; mp4 above 720p usually needs a merge.
        if opts.fmt == "mp3":
            return DownloadResult(url, False, error="ffmpeg is required for MP3 output but was not found on PATH.")

    ydl_opts = _build_ydl_opts(opts, progress_hook)
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                return DownloadResult(url, False, error="Nothing was downloaded (extraction failed).")
            title = info.get("title") or info.get("id")
            filepath = None
            if "requested_downloads" in info and info["requested_downloads"]:
                filepath = info["requested_downloads"][0].get("filepath")
            return DownloadResult(url, True, title=title, filepath=filepath)
    except Exception as exc:  # noqa: BLE001  — surface any yt-dlp error cleanly
        return DownloadResult(url, False, error=str(exc))


def download_many(
    urls: Iterable[str],
    opts: Optional[DownloadOptions] = None,
    progress_hook: Optional[Callable] = None,
    on_item_done: Optional[Callable[[DownloadResult], None]] = None,
) -> List[DownloadResult]:
    """Download a list of URLs one after another (bulk mode)."""
    opts = opts or DownloadOptions()
    results: List[DownloadResult] = []
    for raw in urls:
        url = raw.strip()
        if not url or url.startswith("#"):
            continue
        res = download(url, opts, progress_hook)
        results.append(res)
        if on_item_done:
            on_item_done(res)
    return results
