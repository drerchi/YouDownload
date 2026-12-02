"""YouDownload — a friendly YouTube downloader built on yt-dlp + ffmpeg.

Public API:
    from youdownload import download, DownloadOptions, QUALITY_CHOICES
"""
from .core import (
    DownloadOptions,
    DownloadResult,
    download,
    download_many,
    probe,
    QUALITY_CHOICES,
    FORMAT_CHOICES,
    ffmpeg_available,
)

__all__ = [
    "DownloadOptions",
    "DownloadResult",
    "download",
    "download_many",
    "probe",
    "QUALITY_CHOICES",
    "FORMAT_CHOICES",
    "ffmpeg_available",
]

__version__ = "1.0.0"
