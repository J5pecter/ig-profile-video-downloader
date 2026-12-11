"""Instagram profile video downloader + caption exporter.

Uses Instaloader to walk a public profile (or a private one you follow, if you
provide your own session cookie), downloads every video into organised folders,
and writes all captions / descriptions to an Excel workbook.
"""

from __future__ import annotations

import os
import re
import secrets
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

import instaloader
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_ROOT = Path(os.environ.get("IG_DOWNLOAD_DIR") or BASE_DIR / "downloads")

# Where each kind of video goes inside downloads/<username>/
FOLDERS = {
    "clips": "Reels",
    "igtv": "IGTV",
    "feed": "Feed Videos",
    "carousel_container": "Carousel Videos",
}

RESERVED_PATHS = {
    "p", "reel", "reels", "tv", "stories", "explore", "accounts", "direct",
}

EXCEL_HEADERS = [
    "#", "Shortcode", "Post URL", "Type", "Date (UTC)", "Caption / Description",
    "Hashtags", "Mentions", "Accessibility Description", "Likes", "Comments",
    "Video Views", "Duration (s)", "Location", "Saved Video File(s)",
]


def parse_username(text: str) -> str:
    """Accept a profile URL, @handle or bare username and return the username."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Please paste an Instagram profile link.")
    m = re.search(r"instagram\.com/([^/?#]+)", text, re.I)
    name = m.group(1) if m else text.lstrip("@")
    name = name.strip().strip("/")
    if name.lower() in RESERVED_PATHS:
        raise ValueError(
            "That looks like a post/reel link. Paste the profile link instead, "
            "e.g. https://www.instagram.com/username/"
        )
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", name):
        raise ValueError(f"'{name}' is not a valid Instagram username.")
    return name


@dataclass
class Job:
    id: str
    username: str
    max_posts: int = 0              # 0 = all
    session_id: str = ""            # optional sessionid cookie, kept in memory only
    status: str = "queued"          # queued | running | done | error | cancelled
    message: str = "Waiting to start..."
    scanned: int = 0
    videos_found: int = 0
    videos_downloaded: int = 0
    videos_skipped: int = 0
    total_posts: int | None = None
    log: list[str] = field(default_factory=list)
    folder: str = ""
    excel_path: str = ""
    cancel_flag: threading.Event = field(default_factory=threading.Event)
    rows: list[list] = field(default_factory=list)

    def add_log(self, line: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"[{stamp}] {line}")
        self.message = line

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "status": self.status,
            "message": self.message,
            "scanned": self.scanned,
            "total_posts": self.total_posts,
            "videos_found": self.videos_found,
            "videos_downloaded": self.videos_downloaded,
            "videos_skipped": self.videos_skipped,
            "folder": self.folder,
            "excel_ready": bool(self.excel_path) and Path(self.excel_path).exists(),
            "log": self.log[-60:],
        }


def _make_loader(job: Job) -> instaloader.Instaloader:
    L = instaloader.Instaloader(
        quiet=True,
        download_pictures=False,
        download_videos=True,
        download_video_thumbnails=False,
        download_geotags=False,
        download_comments=False,
        save_metadata=False,
        compress_json=False,
        max_connection_attempts=3,
        request_timeout=60,
    )
    if job.session_id and not _load_browser_session(L, job):
        job.session_id = ""
        return _make_loader(job)  # fresh, anonymous loader
    return L


def _load_browser_session(L: instaloader.Instaloader, job: Job) -> bool:
    """Log in with the user's own browser `sessionid` cookie.

    Instaloader needs sessionid + ds_user_id + csrftoken. The user id is the
    part of the sessionid before the first ':' (URL-encoded as %3A), and the
    csrftoken just has to match between cookie and header, so we make one up.
    """
    raw = job.session_id.strip().strip('"').strip("'")
    # Accept a whole "Cookie:" header / cookie string, not just the bare value.
    found = re.search(r"(?:^|[;\s])sessionid=([^;\s]+)", raw, re.I)
    if found:
        raw = found.group(1)
    raw = raw.split(";", 1)[0].strip().strip('"')
    m = re.match(r"(\d+)", unquote(raw))
    if not m:
        # Describe the value's shape only - never print the value itself.
        job.add_log(
            "The sessionid value doesn't look right: a real one starts with digits "
            f"(your user ID) followed by %3A. Got {len(raw)} chars, "
            f"starts with a {'letter' if raw[:1].isalpha() else 'symbol' if raw else 'nothing'}, "
            f"{'contains' if '%3A' in raw or ':' in raw else 'no'} %3A separator. "
            "Continuing without login."
        )
        return False
    L.load_session("session-user", {
        "sessionid": raw,
        "ds_user_id": m.group(1),
        "csrftoken": secrets.token_hex(16),
    })
    try:
        who = L.test_login()
    except Exception as e:  # pragma: no cover - network dependent
        who = None
        job.add_log(f"Login check error: {e}")
    if who:
        L.context.username = who
        job.add_log(f"Using your Instagram session (logged in as @{who}).")
        return True
    job.add_log("Instagram did not accept the sessionid cookie (expired, copied incompletely, "
                "or blocked from this server). Continuing without login.")
    return False


def _post_kind(post: instaloader.Post) -> str:
    if post.typename == "GraphSidecar":
        return "carousel_container"
    product = (getattr(post, "product_type", None) or "").lower()
    if product == "clips":
        return "clips"
    if product == "igtv":
        return "igtv"
    return "feed"


def _video_urls(post: instaloader.Post) -> list[str]:
    if post.typename == "GraphSidecar":
        return [n.video_url for n in post.get_sidecar_nodes() if n.is_video and n.video_url]
    if post.is_video and post.video_url:
        return [post.video_url]
    return []


def _existing_file(stem: Path) -> Path | None:
    for ext in (".mp4", ".mov", ".webm"):
        p = stem.with_suffix(ext)
        if p.exists() and p.stat().st_size > 0:
            return p
    return None


_ILLEGAL_XLSX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean(value):
    """Strip characters Excel can't store and stop text being read as a formula."""
    if isinstance(value, str):
        value = _ILLEGAL_XLSX.sub("", value)
        if value.startswith("="):  # openpyxl would store this as a formula
            value = "'" + value
        return value[:32000]  # Excel cell limit is 32,767 chars
    return value


def _write_excel(job: Job) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Videos"
    ws.append(EXCEL_HEADERS)
    for row in job.rows:
        ws.append([_clean(v) for v in row])

    header_fill = PatternFill("solid", fgColor="1F2937")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    widths = [5, 14, 42, 16, 19, 70, 30, 22, 40, 10, 10, 12, 12, 22, 60]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        url_cell = row[2]
        if url_cell.value:
            url_cell.hyperlink = url_cell.value
            url_cell.font = Font(color="2563EB", underline="single")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    info = wb.create_sheet("Summary")
    info.append(["Profile", f"@{job.username}"])
    info.append(["Profile URL", f"https://www.instagram.com/{job.username}/"])
    info.append(["Exported at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")])
    info.append(["Posts scanned", job.scanned])
    info.append(["Video posts", job.videos_found])
    info.append(["Video files saved", job.videos_downloaded + job.videos_skipped])
    info.append(["Folder", job.folder])
    info.column_dimensions["A"].width = 20
    info.column_dimensions["B"].width = 70

    tmp = Path(job.excel_path).with_suffix(".tmp.xlsx")
    wb.save(tmp)
    tmp.replace(job.excel_path)


def run_job(job: Job) -> None:
    job.status = "running"
    try:
        profile_dir = DOWNLOAD_ROOT / job.username
        profile_dir.mkdir(parents=True, exist_ok=True)
        job.folder = str(profile_dir)
        job.excel_path = str(profile_dir / f"{job.username}_captions.xlsx")

        L = _make_loader(job)
        job.add_log(f"Looking up @{job.username} ...")
        profile = instaloader.Profile.from_username(L.context, job.username)
        if profile.is_private and not profile.followed_by_viewer:
            raise RuntimeError(
                "This profile is private. Only profiles that are public (or that "
                "you follow, with your session cookie added) can be downloaded."
            )
        job.total_posts = profile.mediacount
        count = f"{profile.mediacount} posts" if profile.mediacount else "post count hidden"
        job.add_log(f"Found @{profile.username} ({count}). Scanning for videos...")

        # Bio goes into the Summary sheet via a pseudo-row at the top of the log.
        for post in profile.get_posts():
            if job.cancel_flag.is_set():
                job.status = "cancelled"
                job.add_log("Cancelled by user.")
                break
            if job.max_posts and job.scanned >= job.max_posts:
                job.add_log(f"Reached the limit of {job.max_posts} posts.")
                break
            job.scanned += 1

            try:
                urls = _video_urls(post)
            except Exception as e:  # sidecar fetch can fail on flaky connections
                job.add_log(f"Skipped {post.shortcode}: {e}")
                continue
            if not urls:
                continue

            job.videos_found += 1
            kind = _post_kind(post)
            folder = profile_dir / FOLDERS[kind]
            folder.mkdir(exist_ok=True)
            date_str = post.date_utc.strftime("%Y-%m-%d")

            saved: list[str] = []
            for idx, url in enumerate(urls, start=1):
                suffix = f"_{idx}" if len(urls) > 1 else ""
                stem = folder / f"{date_str}_{post.shortcode}{suffix}"
                existing = _existing_file(stem)
                if existing:
                    job.videos_skipped += 1
                    saved.append(str(existing.relative_to(profile_dir)))
                    continue
                L.download_pic(str(stem), url, post.date_utc)
                got = _existing_file(stem)
                if got:
                    job.videos_downloaded += 1
                    saved.append(str(got.relative_to(profile_dir)))

            caption = post.caption or ""
            location = ""
            try:
                if post.location:
                    location = post.location.name
            except Exception:
                pass
            job.rows.append([
                len(job.rows) + 1,
                post.shortcode,
                f"https://www.instagram.com/p/{post.shortcode}/",
                FOLDERS[kind],
                post.date_utc.strftime("%Y-%m-%d %H:%M"),
                caption,
                " ".join(f"#{t}" for t in post.caption_hashtags),
                " ".join(f"@{m}" for m in post.caption_mentions),
                getattr(post, "accessibility_caption", None) or "",
                post.likes,
                post.comments,
                post.video_view_count if post.is_video else None,
                round(post.video_duration, 1) if post.is_video and post.video_duration else None,
                location,
                "\n".join(saved),
            ])
            job.add_log(
                f"Saved {post.shortcode} ({FOLDERS[kind]}, {len(saved)} file"
                f"{'s' if len(saved) != 1 else ''})"
            )
            if len(job.rows) % 10 == 0:
                _write_excel(job)
            time.sleep(0.5)  # be gentle with Instagram

        _write_excel(job)
        if job.status == "running":
            job.status = "done"
            job.add_log(
                f"Finished: {job.videos_found} video posts, "
                f"{job.videos_downloaded} new files, {job.videos_skipped} already saved. "
                f"Excel saved."
            )
    except instaloader.exceptions.ProfileNotExistsException:
        job.status = "error"
        job.add_log(f"Profile @{job.username} does not exist.")
    except instaloader.exceptions.LoginRequiredException:
        job.status = "error"
        if job.session_id:
            job.add_log("Instagram still asked for a login: the sessionid cookie is expired, "
                        "was copied incompletely, or is blocked from this server. Copy a fresh one.")
        else:
            job.add_log("Instagram requires login for this. Add your sessionid cookie and try again.")
    except (instaloader.exceptions.ConnectionException,
            instaloader.exceptions.QueryReturnedBadRequestException) as e:
        job.status = "error"
        job.add_log(
            f"Instagram blocked or rate-limited the request: {e}. "
            "Wait a while, or add your sessionid cookie, then run again "
            "(already-downloaded videos are skipped)."
        )
    except Exception as e:
        job.status = "error"
        job.add_log(f"Error: {e}")
        traceback.print_exc()
    finally:
        if job.rows:
            try:
                _write_excel(job)
            except Exception:
                traceback.print_exc()
