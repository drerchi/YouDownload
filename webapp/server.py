"""Local web server for YouDownload.

Serves the web UI and exposes a small JSON/SSE API that drives the download
engine in ``youdownload.core``. Everything runs on your machine — yt-dlp and
ffmpeg cannot run inside a browser, so this lightweight server is what the page
talks to.

Run:
    python -m webapp.server
Then open http://localhost:8000 in your browser.

CORS is permissive so the page can also be opened from GitHub Pages while this
server runs locally (browsers treat http://localhost as a secure context).
"""
from __future__ import annotations

import json
import os
import queue
import threading
import uuid
import zipfile
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_file
from flask import stream_with_context

from youdownload.core import (
    DownloadOptions,
    download_many,
    ffmpeg_available,
    probe,
    QUALITY_CHOICES,
    AUDIO_BITRATES,
)

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_ROOT = (BASE_DIR.parent / "downloads").resolve()
DOWNLOAD_ROOT.mkdir(exist_ok=True)

app = Flask(__name__, static_folder=str(BASE_DIR / "static"), static_url_path="")

# In-memory job registry. Fine for a single-user local tool.
JOBS: dict[str, dict] = {}


# --------------------------------------------------------------------------
# CORS (so a GitHub Pages copy of the UI can call this local server)
# --------------------------------------------------------------------------
@app.after_request
def add_cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


@app.route("/api/<path:_any>", methods=["OPTIONS"])
def cors_preflight(_any):
    return ("", 204)


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
@app.route("/")
def index():
    return app.send_static_file("index.html")


@app.route("/api/health")
def health():
    return jsonify({
        "ok": True,
        "ffmpeg": ffmpeg_available(),
        "qualities": QUALITY_CHOICES,
        "bitrates": AUDIO_BITRATES,
    })


# --------------------------------------------------------------------------
# Probe a URL for title / available qualities / playlist size
# --------------------------------------------------------------------------
@app.route("/api/info", methods=["POST"])
def api_info():
    data = request.get_json(force=True, silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "No URL provided."}), 400
    try:
        info = probe(url)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": str(exc)}), 502

    is_playlist = info.get("_type") == "playlist" or bool(info.get("entries"))
    heights = set()
    if not is_playlist:
        for f in info.get("formats") or []:
            h = f.get("height")
            if h and f.get("vcodec") not in (None, "none"):
                heights.add(int(h))
    result = {
        "title": info.get("title") or info.get("id"),
        "uploader": info.get("uploader"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "is_playlist": is_playlist,
        "playlist_count": info.get("playlist_count") or len(info.get("entries") or []) if is_playlist else 1,
        "available_heights": sorted(heights, reverse=True),
    }
    return jsonify(result)


# --------------------------------------------------------------------------
# Start a download job
# --------------------------------------------------------------------------
@app.route("/api/download", methods=["POST"])
def api_download():
    data = request.get_json(force=True, silent=True) or {}
    urls = data.get("urls")
    if isinstance(urls, str):
        urls = [urls]
    urls = [u.strip() for u in (urls or []) if u and u.strip()]
    if not urls:
        return jsonify({"error": "No URLs provided."}), 400

    fmt = data.get("format", "mp4")
    if fmt == "mp3" and not ffmpeg_available():
        return jsonify({"error": "MP3 output needs ffmpeg, which was not found on this machine."}), 400

    job_id = uuid.uuid4().hex[:12]
    job_dir = DOWNLOAD_ROOT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    opts = DownloadOptions(
        fmt=fmt,
        quality=data.get("quality", "1080"),
        audio_bitrate=data.get("bitrate", "192"),
        output_dir=str(job_dir),
        playlist=bool(data.get("playlist", True)),
        write_thumbnail=bool(data.get("thumbnail", False)),
    )

    q: "queue.Queue[dict]" = queue.Queue()
    JOBS[job_id] = {"queue": q, "dir": job_dir, "status": "running",
                    "files": [], "title": None, "error": None}

    threading.Thread(target=_run_job, args=(job_id, urls, opts, q),
                     daemon=True).start()
    return jsonify({"job_id": job_id})


def _run_job(job_id, urls, opts, q):
    def hook(d):
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct = (done / total * 100) if total else 0
            q.put({
                "type": "progress",
                "percent": round(pct, 1),
                "speed": (d.get("_speed_str") or "").strip(),
                "eta": (d.get("_eta_str") or "").strip(),
                "filename": Path(d.get("filename", "")).name,
            })
        elif d.get("status") == "finished":
            q.put({"type": "progress", "percent": 100,
                   "filename": Path(d.get("filename", "")).name,
                   "note": "converting / merging…"})

    def on_item(res):
        if res.ok:
            q.put({"type": "item", "ok": True, "title": res.title})
            if JOBS[job_id]["title"] is None:
                JOBS[job_id]["title"] = res.title
        else:
            q.put({"type": "item", "ok": False, "url": res.url, "error": res.error})

    try:
        download_many(urls, opts, progress_hook=hook, on_item_done=on_item)
        files = [p for p in JOBS[job_id]["dir"].rglob("*") if p.is_file()]
        JOBS[job_id]["files"] = files
        JOBS[job_id]["status"] = "done"
        q.put({"type": "done", "file_count": len(files),
               "download_url": f"/api/file/{job_id}"})
    except Exception as exc:  # noqa: BLE001
        JOBS[job_id]["status"] = "error"
        JOBS[job_id]["error"] = str(exc)
        q.put({"type": "error", "error": str(exc)})


# --------------------------------------------------------------------------
# Server-Sent Events progress stream
# --------------------------------------------------------------------------
@app.route("/api/progress/<job_id>")
def api_progress(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "Unknown job."}), 404

    @stream_with_context
    def gen():
        q = job["queue"]
        while True:
            try:
                event = q.get(timeout=30)
            except queue.Empty:
                yield ": keep-alive\n\n"
                continue
            yield f"data: {json.dumps(event)}\n\n"
            if event.get("type") in ("done", "error"):
                break

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


# --------------------------------------------------------------------------
# Serve the finished file(s) to the browser
# --------------------------------------------------------------------------
@app.route("/api/file/<job_id>")
def api_file(job_id):
    job = JOBS.get(job_id)
    if not job or job["status"] != "done":
        return jsonify({"error": "File not ready."}), 404
    files = job["files"]
    if not files:
        return jsonify({"error": "No output files were produced."}), 404
    if len(files) == 1:
        return send_file(str(files[0]), as_attachment=True,
                         download_name=files[0].name)
    # Multiple files (playlist / bulk) -> zip them.
    zip_path = job["dir"] / f"YouDownload_{job_id}.zip"
    if not zip_path.exists():
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
            for f in files:
                zf.write(f, arcname=f.relative_to(job["dir"]))
    return send_file(str(zip_path), as_attachment=True,
                     download_name=f"YouDownload_{job_id}.zip")


def main():
    host = os.environ.get("YD_HOST", "127.0.0.1")
    port = int(os.environ.get("YD_PORT", "8000"))
    print(f"\n  YouDownload web UI  →  http://localhost:{port}\n"
          f"  ffmpeg: {'found' if ffmpeg_available() else 'NOT found (MP3/1080p+ disabled)'}\n"
          f"  Press Ctrl+C to stop.\n")
    app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
