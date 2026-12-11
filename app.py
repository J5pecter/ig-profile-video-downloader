"""Local web UI: python app.py  ->  http://127.0.0.1:5000"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import uuid
import webbrowser

from flask import Flask, abort, jsonify, render_template, request, send_file

from downloader import Job, parse_username, run_job

app = Flask(__name__)
JOBS: dict[str, Job] = {}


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
    port = int(os.environ.get("PORT", 5000))
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    app.run(host="127.0.0.1", port=port, debug=False)
