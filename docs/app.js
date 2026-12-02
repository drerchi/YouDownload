/* YouDownload web UI logic.
 * Talks to the local Flask server. When this page is served by that server
 * (http://localhost:8000) the API is same-origin; when it's opened from
 * GitHub Pages, it falls back to http://localhost:8000 (browsers allow https
 * pages to reach http://localhost). You can override with ?api=http://host:port
 */
(function () {
  "use strict";

  const REPO_URL = "https://github.com/drerchi/YouDownload";
  document.getElementById("repoLink").href = REPO_URL;

  // ---- Resolve API base ------------------------------------------------
  const params = new URLSearchParams(location.search);
  let API = params.get("api");
  if (!API) {
    const sameOrigin = location.protocol.startsWith("http") &&
                       location.hostname !== "" &&
                       location.port !== "" ; // served by Flask
    API = (location.hostname === "localhost" || location.hostname === "127.0.0.1")
      ? location.origin
      : "http://localhost:8000";
  }
  API = API.replace(/\/+$/, "");

  const $ = (id) => document.getElementById(id);
  const banner = $("backendBanner");

  let fmt = "mp4";
  let currentJob = null;

  // ---- Backend health check -------------------------------------------
  function checkHealth() {
    fetch(API + "/api/health").then(r => r.json()).then(h => {
      banner.className = "banner banner-ok";
      banner.textContent = h.ffmpeg
        ? "✓ Local engine connected — ffmpeg ready. All qualities available."
        : "⚠ Engine connected, but ffmpeg is missing — MP3 and 1080p+ merging won't work. Install: winget install Gyan.FFmpeg";
      populateSelect($("quality"), h.qualities, "1080", labelQuality);
      populateSelect($("bitrate"), h.bitrates, "192", (b) => b + " kbps");
      $("downloadBtn").disabled = false;
    }).catch(() => {
      banner.className = "banner banner-err";
      banner.innerHTML = "✖ Can't reach the local engine at <code>" + API +
        "</code>. Start it with <code>python -m webapp.server</code>, then reload this page.";
      $("downloadBtn").disabled = true;
    });
  }

  function labelQuality(q) {
    if (q === "best") return "Best available";
    const names = { "2160": "2160p · 4K", "1440": "1440p · 2K", "1080": "1080p · Full HD",
                    "720": "720p · HD", "480": "480p", "360": "360p", "240": "240p" };
    return names[q] || (q + "p");
  }

  function populateSelect(sel, values, def, labeller) {
    if (sel.options.length) return;
    values.forEach(v => {
      const o = document.createElement("option");
      o.value = v; o.textContent = labeller(v);
      if (v === def) o.selected = true;
      sel.appendChild(o);
    });
  }

  // ---- Format toggle ---------------------------------------------------
  document.querySelectorAll(".toggle-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".toggle-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      fmt = btn.dataset.fmt;
      $("qualitySeg").classList.toggle("hidden", fmt !== "mp4");
      $("bitrateSeg").classList.toggle("hidden", fmt !== "mp3");
    });
  });

  // ---- Fetch info ------------------------------------------------------
  $("fetchBtn").addEventListener("click", () => {
    const url = firstUrl();
    if (!url) return;
    $("infoLine").textContent = "Fetching…";
    $("preview").classList.add("hidden");
    fetch(API + "/api/info", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    }).then(r => r.json()).then(info => {
      if (info.error) { $("infoLine").textContent = "⚠ " + info.error; return; }
      $("infoLine").textContent = "";
      $("thumb").src = info.thumbnail || "";
      $("pTitle").textContent = info.title || "(untitled)";
      const bits = [];
      if (info.uploader) bits.push(info.uploader);
      if (info.is_playlist) bits.push("📃 Playlist · " + info.playlist_count + " videos");
      else if (info.duration) bits.push(fmtDur(info.duration));
      if (info.available_heights && info.available_heights.length)
        bits.push("up to " + info.available_heights[0] + "p");
      $("pMeta").textContent = bits.join("  ·  ");
      $("preview").classList.remove("hidden");
    }).catch(() => { $("infoLine").textContent = "⚠ Could not reach the engine."; });
  });

  function firstUrl() {
    return ($("urls").value.split("\n").map(s => s.trim()).filter(Boolean))[0] || "";
  }
  function allUrls() {
    return $("urls").value.split("\n").map(s => s.trim())
      .filter(s => s && !s.startsWith("#"));
  }
  function fmtDur(s) {
    s = Math.round(s); const m = Math.floor(s / 60), sec = s % 60;
    const h = Math.floor(m / 60);
    return h ? `${h}:${String(m % 60).padStart(2,"0")}:${String(sec).padStart(2,"0")}`
             : `${m}:${String(sec).padStart(2,"0")}`;
  }

  // ---- Download --------------------------------------------------------
  $("downloadBtn").addEventListener("click", () => {
    const urls = allUrls();
    if (!urls.length) { alert("Paste at least one URL."); return; }

    const payload = {
      urls,
      format: fmt,
      quality: $("quality").value,
      bitrate: $("bitrate").value,
      playlist: $("optPlaylist").checked,
      thumbnail: $("optThumb").checked,
    };

    $("downloadBtn").disabled = true;
    $("progressCard").classList.remove("hidden");
    $("saveLink").classList.add("hidden");
    $("log").textContent = "";
    setProgress(0, "Starting…");
    $("progressCard").scrollIntoView({ behavior: "smooth" });

    fetch(API + "/api/download", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(r => r.json()).then(res => {
      if (res.error) { fail(res.error); return; }
      currentJob = res.job_id;
      streamProgress(res.job_id);
    }).catch(() => fail("Could not reach the engine."));
  });

  function streamProgress(jobId) {
    const es = new EventSource(API + "/api/progress/" + jobId);
    es.onmessage = (ev) => {
      const e = JSON.parse(ev.data);
      if (e.type === "progress") {
        setProgress(e.percent || 0,
          (e.filename ? e.filename + "  " : "") +
          (e.note ? e.note : (e.speed ? e.speed + "  ETA " + (e.eta || "?") : "")));
      } else if (e.type === "item") {
        log(e.ok ? "✓ " + e.title : "✗ " + e.url + "\n    " + e.error);
      } else if (e.type === "done") {
        es.close();
        setProgress(100, "Done — " + e.file_count + " file(s) ready.");
        const a = $("saveLink");
        a.href = API + e.download_url;
        a.classList.remove("hidden");
        a.textContent = e.file_count > 1 ? "💾 Save all (zip)" : "💾 Save file";
        a.click(); // auto-trigger the browser download
        $("downloadBtn").disabled = false;
      } else if (e.type === "error") {
        es.close(); fail(e.error);
      }
    };
    es.onerror = () => { es.close(); };
  }

  function setProgress(pct, status) {
    $("pbarFill").style.width = Math.min(100, pct) + "%";
    $("pStatus").textContent = status;
  }
  function log(line) {
    $("log").textContent += line + "\n";
    $("log").scrollTop = $("log").scrollHeight;
  }
  function fail(msg) {
    setProgress(0, "⚠ " + msg);
    $("downloadBtn").disabled = false;
  }

  checkHealth();
})();
