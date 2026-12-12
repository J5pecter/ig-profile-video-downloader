"""Local dashboard: runner, GitHub queue, live progress, downloaded profiles, PC health.

Served by app.py at http://127.0.0.1:5000/dashboard. Only answers requests to
127.0.0.1 / localhost, and every action needs a custom header, so other web
pages in your browser cannot drive it.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, abort, jsonify, render_template, request, send_file

from downloader import DOWNLOAD_ROOT, FOLDERS, parse_username

BASE_DIR = Path(__file__).resolve().parent
RUNNER_DIR = Path(os.environ.get("IG_RUNNER_DIR", r"D:\AAAA\ig-actions-runner"))
RUNS_FILE = BASE_DIR / "dashboard_runs.json"
WORKFLOW = "download.yml"
STARTUP_DIR = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"

bp = Blueprint("dashboard", __name__)
_lock = threading.Lock()
_cache: dict[str, tuple[float, object]] = {}
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


# --------------------------------------------------------------------- security
@bp.before_request
def _local_only():
    host = (request.host or "").split(":")[0]
    if host not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method == "POST" and request.headers.get("X-Dashboard") != "1":
        abort(403)


# ---------------------------------------------------------------------- helpers
def _cached(key: str, ttl: float, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    try:
        val = fn()
    except Exception as e:  # keep the dashboard alive if one source fails
        val = {"error": str(e)}
    with _lock:
        _cache[key] = (now, val)
    return val


def _bust(*keys):
    with _lock:
        for k in keys:
            _cache.pop(k, None)


def _run(cmd: list[str], timeout=20) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          cwd=BASE_DIR, creationflags=NO_WINDOW).stdout.strip()


def _repo() -> str:
    def find():
        url = _run(["git", "remote", "get-url", "origin"])
        m = re.search(r"github\.com[/:]([^/]+/[^/.]+)", url)
        return m.group(1) if m else ""
    return _cached("repo", 3600, find)


def _token() -> str:
    return _cached("token", 3600, lambda: _run(["gh", "auth", "token"]))


def _gh(path: str, method="GET", body: dict | None = None, raw=False):
    req = urllib.request.Request(
        f"https://api.github.com{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None)
    req.add_unredirected_header("Authorization", f"Bearer {_token()}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "ig-downloader-dashboard")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read()
    if raw:
        return data.decode("utf-8", "replace")
    return json.loads(data) if data else {}


def _load_runs_map() -> dict:
    try:
        return json.loads(RUNS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_runs_map(m: dict) -> None:
    RUNS_FILE.write_text(json.dumps(m, indent=2), encoding="utf-8")


def _iso(s: str | None):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


# -------------------------------------------------------------------- GitHub
def _runner_info():
    data = _gh(f"/repos/{_repo()}/actions/runners")
    out = [{"name": r["name"], "status": r["status"], "busy": r["busy"],
            "labels": [l["name"] for l in r["labels"]]} for r in data.get("runners", [])]
    return {"runners": out}


def _profile_from_log(run_id: int) -> dict:
    jobs = _gh(f"/repos/{_repo()}/actions/runs/{run_id}/jobs").get("jobs", [])
    if not jobs:
        return {}
    text = _gh(f"/repos/{_repo()}/actions/jobs/{jobs[0]['id']}/logs", raw=True)
    info = {}
    js, je = _iso(jobs[0].get("started_at")), _iso(jobs[0].get("completed_at"))
    if js and je:
        info["seconds"] = int((je - js).total_seconds())
    m = re.search(r"Looking up @([A-Za-z0-9._]+)", text)
    if m:
        info["profile"] = m.group(1)
    m = re.search(r"\] (Finished: .+|Instagram .+|Error: .+|Profile .+|This profile .+|Cancelled by user\.)\s*$",
                  text, re.M)
    if m:
        info["result"] = m.group(1).strip()
    return info


def _runs_info():
    data = _gh(f"/repos/{_repo()}/actions/workflows/{WORKFLOW}/runs?per_page=100")
    rmap = _load_runs_map()
    changed = False
    runs = []
    for r in data.get("workflow_runs", []):
        rid = str(r["id"])
        meta = rmap.get(rid, {})
        if not meta.get("profile"):
            m = re.search(r"instagram\.com/([A-Za-z0-9._]+)|^IG @?([A-Za-z0-9._]+)$", r.get("display_title") or "")
            if m:
                meta["profile"] = m.group(1) or m.group(2)
        if r["status"] == "completed" and "result" not in meta:
            try:
                meta.update(_profile_from_log(r["id"]))
            except Exception:
                pass
            meta.setdefault("result", "")
            rmap[rid] = meta
            changed = True
        # Time the job actually ran (a queued run's own clock starts when it was queued).
        seconds = meta.get("seconds")
        if r["status"] == "in_progress":
            try:
                job = _gh(f"/repos/{_repo()}/actions/runs/{r['id']}/jobs").get("jobs", [{}])[0]
                js = _iso(job.get("started_at"))
                seconds = int((datetime.now(timezone.utc) - js).total_seconds()) if js else None
            except Exception:
                seconds = None
        elif r["status"] == "completed" and seconds is None:
            s, e = _iso(r.get("run_started_at")), _iso(r.get("updated_at"))
            seconds = int((e - s).total_seconds()) if s and e else None
        runs.append({
            "id": r["id"], "status": r["status"], "conclusion": r.get("conclusion") or "",
            "profile": meta.get("profile", ""), "result": meta.get("result", ""),
            "created": r["created_at"], "started": r.get("run_started_at"),
            "seconds": seconds,
            "url": r["html_url"],
        })
    if changed:
        _save_runs_map(rmap)
    return {"runs": runs}


# --------------------------------------------------------------- local state
def _runner_process() -> bool:
    if sys.platform != "win32":
        return False
    out = _run(["tasklist", "/FI", "IMAGENAME eq Runner.Listener.exe", "/NH"], timeout=10)
    return "Runner.Listener" in out


_LINE = re.compile(r"^\S+Z \[(\d\d:\d\d:\d\d)\] (.*)$")
_POSTS_TOTAL: dict[str, object] = {}


def _live_job():
    pages = RUNNER_DIR / "_diag" / "pages"
    if not pages.exists():
        return None
    files = sorted(pages.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    seen = set()
    for f in files[:12]:
        if time.time() - f.stat().st_mtime > 900:
            break
        # A step's log is split into pages: <timeline>_<record>_<n>.log
        stem = f.stem.rsplit("_", 1)[0]
        if stem in seen:
            continue
        seen.add(stem)
        parts = sorted(pages.glob(f"{stem}_*.log"),
                       key=lambda p: int(p.stem.rsplit("_", 1)[1]) if p.stem.rsplit("_", 1)[1].isdigit() else 0)
        text = "\n".join(p.read_text(encoding="utf-8-sig", errors="replace") for p in parts)
        if "Looking up @" not in text and "] Saved " not in text:
            continue
        lines = [m.groups() for m in map(_LINE.match, text.splitlines()) if m]
        profile = next((re.search(r"Looking up @([A-Za-z0-9._]+)", t).group(1)
                        for _, t in lines if "Looking up @" in t), "")
        saved = [(ts, t) for ts, t in lines if t.startswith("Saved ")]
        found = next((t for _, t in lines if t.startswith("Found @")), "")
        total = re.search(r"\((\d+) posts\)", found)
        # The runner uploads and deletes finished log pages, so remember what
        # the first page told us.
        if profile and total:
            _POSTS_TOTAL[profile] = int(total.group(1))
        elif not profile and _POSTS_TOTAL.get("_last"):
            profile = _POSTS_TOTAL["_last"]
        if profile:
            _POSTS_TOTAL["_last"] = profile
        rate = None
        if len(saved) >= 2:
            fmt = "%H:%M:%S"
            first = datetime.strptime(saved[max(0, len(saved) - 30)][0], fmt)
            last = datetime.strptime(saved[-1][0], fmt)
            mins = ((last - first).total_seconds() % 86400) / 60
            n = min(30, len(saved)) - 1
            rate = round(n / mins, 1) if mins > 0 else None
        return {
            "profile": profile, "posts_total": _POSTS_TOTAL.get(profile),
            "saved_posts": len(saved), "rate_per_min": rate,
            "updated": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds"),
            "log": [f"[{ts}] {t}" for ts, t in lines[-14:]],
        }
    return None


def _excel_rows(path: Path) -> int | None:
    key = f"xl:{path}:{path.stat().st_mtime}"

    def count():
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True)
        n = max(0, (wb["Videos"].max_row or 1) - 1)
        wb.close()
        return n
    v = _cached(key, 10 ** 9, count)
    return v if isinstance(v, int) else None


def _profiles():
    root = DOWNLOAD_ROOT
    out = []
    if not root.exists():
        return out
    for d in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
        by_type, size, dates, newest = {}, 0, [], 0.0
        for sub in FOLDERS.values():
            sd = d / sub
            if not sd.is_dir():
                continue
            vids = [f for f in sd.iterdir() if f.suffix.lower() in (".mp4", ".mov", ".webm")]
            if vids:
                by_type[sub] = len(vids)
            for f in vids:
                st = f.stat()
                size += st.st_size
                newest = max(newest, st.st_ctime)
                dates.append(f.name[:10])
        xl = d / f"{d.name}_captions.xlsx"
        out.append({
            "name": d.name, "videos": sum(by_type.values()), "by_type": by_type,
            "mb": round(size / 1048576, 1),
            "from": min(dates) if dates else None, "to": max(dates) if dates else None,
            "newest": datetime.fromtimestamp(newest).isoformat(timespec="seconds") if newest else None,
            "excel_rows": _excel_rows(xl) if xl.exists() else None,
        })
    return out


class _MEMSTAT(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def _system():
    info: dict = {"disks": []}
    if sys.platform == "win32":
        ms = _MEMSTAT()
        ms.dwLength = ctypes.sizeof(ms)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
        gb = 1024 ** 3
        info.update(ram_total=round(ms.ullTotalPhys / gb, 1), ram_free=round(ms.ullAvailPhys / gb, 1),
                    commit_total=round(ms.ullTotalPageFile / gb, 1),
                    commit_free=round(ms.ullAvailPageFile / gb, 1))
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                               r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management")
            files = winreg.QueryValueEx(k, "PagingFiles")[0]
            names = [f.split(" ")[0] for f in files if f.strip()]
            # "?:\pagefile.sys" means Windows-managed on the system drive (C:)
            info["pagefile"] = ", ".join(
                "C:\\pagefile.sys (Windows-managed)" if n.startswith("?:") else n for n in names)
        except Exception:
            info["pagefile"] = "?"
    for drive in ("C:\\", "D:\\"):
        try:
            u = shutil.disk_usage(drive)
            info["disks"].append({"drive": drive[:2], "free_gb": round(u.free / 1024 ** 3, 1),
                                  "total_gb": round(u.total / 1024 ** 3, 1)})
        except OSError:
            pass
    return info


# ------------------------------------------------------------------- routes
@bp.get("/dashboard")
def page():
    return render_template("dashboard.html")


@bp.get("/api/dash/summary")
def summary():
    runner = _cached("runner", 15, _runner_info)
    runs = _cached("runs", 15, _runs_info)
    return jsonify(
        repo=_repo(),
        runner=runner,
        runner_process=_cached("rproc", 10, _runner_process),
        autostart={"runner": (STARTUP_DIR / "IG Downloader Runner.lnk").exists(),
                   "dashboard": (STARTUP_DIR / "IG Downloader Dashboard.lnk").exists()},
        runs=runs,
        live=_live_job(),
        profiles=_cached("profiles", 4, _profiles),
        system=_cached("system", 5, _system),
        download_root=str(DOWNLOAD_ROOT),
        generated=datetime.now().isoformat(timespec="seconds"),
    )


@bp.post("/api/dash/dispatch")
def dispatch():
    data = request.get_json(force=True, silent=True) or {}
    raw = re.split(r"[\s,]+", data.get("profiles", ""))
    try:
        max_posts = str(max(0, int(data.get("max_posts") or 0)))
    except ValueError:
        max_posts = "0"
    queued, errors = [], []
    for item in filter(None, raw):
        try:
            name = parse_username(item)
        except ValueError as e:
            errors.append(f"{item}: {e}")
            continue
        try:
            _gh(f"/repos/{_repo()}/actions/workflows/{WORKFLOW}/dispatches", "POST",
                {"ref": "main", "inputs": {"profile_url": f"https://www.instagram.com/{name}/",
                                           "max_posts": max_posts}})
            queued.append(name)
            time.sleep(1)
        except urllib.error.HTTPError as e:
            errors.append(f"{name}: GitHub said {e.code}")
    _bust("runs", "runner")
    return jsonify(queued=queued, errors=errors)


@bp.post("/api/dash/cancel/<int:run_id>")
def cancel(run_id):
    _gh(f"/repos/{_repo()}/actions/runs/{run_id}/cancel", "POST")
    _bust("runs", "runner")
    return jsonify(ok=True)


@bp.post("/api/dash/cancel-queued")
def cancel_queued():
    n = 0
    for r in _runs_info()["runs"]:
        if r["status"] in ("queued", "waiting", "pending"):
            try:
                _gh(f"/repos/{_repo()}/actions/runs/{r['id']}/cancel", "POST")
                n += 1
            except urllib.error.HTTPError:
                pass
    _bust("runs", "runner")
    return jsonify(cancelled=n)


@bp.post("/api/dash/start-runner")
def start_runner():
    lnk = STARTUP_DIR / "IG Downloader Runner.lnk"
    target = lnk if lnk.exists() else RUNNER_DIR / "start-runner.bat"
    subprocess.Popen(["explorer.exe", str(target)], creationflags=NO_WINDOW)
    _bust("rproc", "runner")
    return jsonify(ok=True)


def _profile_dir(name: str) -> Path:
    d = (DOWNLOAD_ROOT / name).resolve()
    if d.parent != DOWNLOAD_ROOT.resolve() or not d.is_dir():
        abort(404)
    return d


@bp.post("/api/dash/open/<name>")
def open_profile(name):
    d = _profile_dir(name) if name != "_root" else DOWNLOAD_ROOT
    if sys.platform == "win32":
        os.startfile(d)  # noqa: S606 - our own downloads folder
    return jsonify(ok=True)


@bp.get("/api/dash/excel/<name>")
def excel(name):
    f = _profile_dir(name) / f"{name}_captions.xlsx"
    if not f.exists():
        abort(404)
    return send_file(f, as_attachment=True)
