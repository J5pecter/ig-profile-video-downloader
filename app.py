"""Local web UI: python app.py  ->  http://127.0.0.1:5000"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import uuid
import webbrowser

from flask import Flask, abort, jsonify, render_template, request, send_file

from dashboard import bp as dashboard_bp
from downloader import Job, parse_username, run_job

app = Flask(__name__)
app.register_blueprint(dashboard_bp)
JOBS: dict[str, Job] = {}


@app.before_request
def _local_only():
    # Only answer this computer (blocks DNS-rebinding) and require a custom
    # header on actions (blocks other web pages posting to us).
    if (request.host or "").split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method == "POST" and request.headers.get("X-Dashboard") != "1":
        abort(403)


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/start")
def start():
    data = request.get_json(force=True, silent=True) or {}
    try:
        username = parse_username(data.get("url", ""))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    try:
        max_posts = max(0, int(data.get("max_posts") or 0))
    except (TypeError, ValueError):
        max_posts = 0
    job = Job(
        id=uuid.uuid4().hex[:10],
        username=username,
        max_posts=max_posts,
        session_id=(data.get("session_id") or "").strip(),
    )
    JOBS[job.id] = job
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return jsonify(job.to_dict())


@app.get("/api/status/<job_id>")
def status(job_id):
    job = JOBS.get(job_id) or abort(404)
    return jsonify(job.to_dict())


@app.post("/api/cancel/<job_id>")
def cancel(job_id):
    job = JOBS.get(job_id) or abort(404)
    job.cancel_flag.set()
    return jsonify(ok=True)


@app.get("/api/excel/<job_id>")
def excel(job_id):
    job = JOBS.get(job_id) or abort(404)
    if not job.excel_path or not os.path.exists(job.excel_path):
        abort(404)
    return send_file(job.excel_path, as_attachment=True)


@app.post("/api/open/<job_id>")
def open_folder(job_id):
    job = JOBS.get(job_id) or abort(404)
    if job.folder and os.path.isdir(job.folder):
        if sys.platform == "win32":
            os.startfile(job.folder)  # noqa: S606 - local folder we created
        elif sys.platform == "darwin":
            subprocess.Popen(["open", job.folder])
        else:
            subprocess.Popen(["xdg-open", job.folder])
    return jsonify(ok=True)


if __name__ == "__main__":
    import socket

    port = int(os.environ.get("PORT", 5000))
    no_browser = "--no-browser" in sys.argv or os.environ.get("NO_BROWSER")
    page = "/dashboard" if "--dashboard" in sys.argv else "/"
    url = f"http://127.0.0.1:{port}{page}"

    with socket.socket() as s:
        already_running = s.connect_ex(("127.0.0.1", port)) == 0
    if already_running:  # server already up (e.g. auto-started): just show it
        if not no_browser:
            webbrowser.open(url)
        sys.exit(0)

    if not no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
