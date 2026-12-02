"""A simple Tkinter desktop GUI for YouDownload.

Run with:  python -m youdownload.gui   (or double-click YouDownload.pyw)

Paste one or many URLs (one per line), choose MP4/MP3 and a quality, pick a
folder, and hit Download. Downloads run on a background thread so the window
stays responsive; a live log and progress bar show what's happening.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .core import (
    DownloadOptions,
    download_many,
    ffmpeg_available,
    find_ffmpeg,
    QUALITY_CHOICES,
    AUDIO_BITRATES,
)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("YouDownload — YouTube to MP4 / MP3")
        self.geometry("720x620")
        self.minsize(640, 560)

        self._msgq: "queue.Queue[tuple]" = queue.Queue()
        self._worker: threading.Thread | None = None

        self._build_widgets()
        self.after(100, self._drain_queue)

    # -- layout -----------------------------------------------------------
    def _build_widgets(self):
        pad = {"padx": 10, "pady": 6}

        tk.Label(self, text="Video / playlist URLs (one per line):",
                 anchor="w").pack(fill="x", **pad)
        self.txt_urls = tk.Text(self, height=8, wrap="none")
        self.txt_urls.pack(fill="both", expand=False, padx=10)

        opts = ttk.Frame(self)
        opts.pack(fill="x", **pad)

        # Format
        ttk.Label(opts, text="Format:").grid(row=0, column=0, sticky="w")
        self.var_fmt = tk.StringVar(value="mp4")
        fmt_box = ttk.Frame(opts)
        fmt_box.grid(row=0, column=1, sticky="w", padx=6)
        ttk.Radiobutton(fmt_box, text="MP4 (video)", variable=self.var_fmt,
                        value="mp4", command=self._on_fmt_change).pack(side="left")
        ttk.Radiobutton(fmt_box, text="MP3 (audio)", variable=self.var_fmt,
                        value="mp3", command=self._on_fmt_change).pack(side="left", padx=8)

        # Quality (mp4)
        ttk.Label(opts, text="Quality:").grid(row=0, column=2, sticky="e")
        self.var_quality = tk.StringVar(value="1080")
        self.cb_quality = ttk.Combobox(opts, textvariable=self.var_quality,
                                       values=QUALITY_CHOICES, width=8, state="readonly")
        self.cb_quality.grid(row=0, column=3, sticky="w", padx=6)

        # Bitrate (mp3)
        ttk.Label(opts, text="MP3 kbps:").grid(row=0, column=4, sticky="e")
        self.var_bitrate = tk.StringVar(value="192")
        self.cb_bitrate = ttk.Combobox(opts, textvariable=self.var_bitrate,
                                       values=AUDIO_BITRATES, width=6, state="disabled")
        self.cb_bitrate.grid(row=0, column=5, sticky="w", padx=6)

        # Output folder
        of = ttk.Frame(self)
        of.pack(fill="x", **pad)
        ttk.Label(of, text="Save to:").pack(side="left")
        self.var_out = tk.StringVar(value=str(Path("downloads").resolve()))
        ttk.Entry(of, textvariable=self.var_out).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(of, text="Browse…", command=self._pick_folder).pack(side="left")

        # Extra toggles
        tf = ttk.Frame(self)
        tf.pack(fill="x", **pad)
        self.var_playlist = tk.BooleanVar(value=True)
        ttk.Checkbutton(tf, text="Download full playlist when URL is a playlist",
                        variable=self.var_playlist).pack(side="left")
        self.var_thumb = tk.BooleanVar(value=False)
        ttk.Checkbutton(tf, text="Embed thumbnail", variable=self.var_thumb).pack(side="left", padx=12)

        # Buttons
        bf = ttk.Frame(self)
        bf.pack(fill="x", **pad)
        self.btn_go = ttk.Button(bf, text="⬇  Download", command=self._start)
        self.btn_go.pack(side="left")
        ttk.Button(bf, text="Clear log", command=lambda: self.txt_log.delete("1.0", "end")).pack(side="left", padx=8)
        self.lbl_status = ttk.Label(bf, text="")
        self.lbl_status.pack(side="left", padx=12)

        self.pb = ttk.Progressbar(self, mode="determinate", maximum=100)
        self.pb.pack(fill="x", padx=10, pady=(0, 6))

        self.txt_log = tk.Text(self, height=10, wrap="word", state="disabled",
                               background="#111", foreground="#ddd")
        self.txt_log.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        if not ffmpeg_available():
            self._log("⚠ ffmpeg not found. MP3 and 1080p+ merging will not work.\n"
                      "   Install it with:  winget install Gyan.FFmpeg  (then reopen).")
        else:
            self._log(f"ffmpeg ready: {find_ffmpeg()}")

    # -- events -----------------------------------------------------------
    def _on_fmt_change(self):
        if self.var_fmt.get() == "mp3":
            self.cb_quality.configure(state="disabled")
            self.cb_bitrate.configure(state="readonly")
        else:
            self.cb_quality.configure(state="readonly")
            self.cb_bitrate.configure(state="disabled")

    def _pick_folder(self):
        folder = filedialog.askdirectory(initialdir=self.var_out.get() or ".")
        if folder:
            self.var_out.set(folder)

    def _start(self):
        if self._worker and self._worker.is_alive():
            return
        urls = [u.strip() for u in self.txt_urls.get("1.0", "end").splitlines()
                if u.strip() and not u.strip().startswith("#")]
        if not urls:
            messagebox.showwarning("YouDownload", "Please paste at least one URL.")
            return
        if self.var_fmt.get() == "mp3" and not ffmpeg_available():
            messagebox.showerror("YouDownload",
                                 "MP3 output needs ffmpeg.\nInstall:  winget install Gyan.FFmpeg")
            return

        opts = DownloadOptions(
            fmt=self.var_fmt.get(),
            quality=self.var_quality.get(),
            audio_bitrate=self.var_bitrate.get(),
            output_dir=self.var_out.get() or "downloads",
            playlist=self.var_playlist.get(),
            write_thumbnail=self.var_thumb.get(),
        )

        self.btn_go.configure(state="disabled")
        self.pb.configure(value=0)
        self.lbl_status.configure(text="Starting…")
        self._log(f"\n=== Downloading {len(urls)} item(s) as "
                  f"{opts.fmt.upper()} ===")

        self._worker = threading.Thread(target=self._run, args=(urls, opts), daemon=True)
        self._worker.start()

    # -- worker thread ----------------------------------------------------
    def _run(self, urls, opts):
        def hook(d):
            if d.get("status") == "downloading":
                pct = (d.get("downloaded_bytes") or 0) / (d.get("total_bytes") or d.get("total_bytes_estimate") or 1) * 100
                self._msgq.put(("progress", pct,
                                f"{Path(d.get('filename','')).name[:40]}  "
                                f"{d.get('_percent_str','').strip()}  {d.get('_speed_str','').strip()}"))
            elif d.get("status") == "finished":
                self._msgq.put(("progress", 100, "post-processing…"))

        def done(res):
            if res.ok:
                self._msgq.put(("log", f"✓ {res.title}"))
            else:
                self._msgq.put(("log", f"✗ {res.url}\n    {res.error}"))

        download_many(urls, opts, progress_hook=hook, on_item_done=done)
        self._msgq.put(("finished", None))

    # -- queue pump (main thread) ----------------------------------------
    def _drain_queue(self):
        try:
            while True:
                kind, *rest = self._msgq.get_nowait()
                if kind == "progress":
                    pct, label = rest
                    self.pb.configure(value=pct)
                    self.lbl_status.configure(text=label)
                elif kind == "log":
                    self._log(rest[0])
                elif kind == "finished":
                    self.btn_go.configure(state="normal")
                    self.lbl_status.configure(text="Done.")
                    self.pb.configure(value=100)
                    self._log("=== Finished ===")
        except queue.Empty:
            pass
        self.after(100, self._drain_queue)

    def _log(self, text):
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", text + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
