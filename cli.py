"""Command-line entry (used by the GitHub Actions workflow).

    python cli.py https://www.instagram.com/username/ [--max-posts N]

Set the IG_SESSIONID environment variable to use your own Instagram session.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time

from downloader import Job, parse_username, run_job


def main() -> int:
    ap = argparse.ArgumentParser(description="Download all videos + captions from an Instagram profile.")
    ap.add_argument("url", help="Profile link, @handle or username")
    ap.add_argument("--max-posts", type=int, default=0, help="Only scan the newest N posts (0 = all)")
    args = ap.parse_args()

    try:
        username = parse_username(args.url)
    except ValueError as e:
        print(f"ERROR: {e}")
        return 2

    job = Job(id="cli", username=username, max_posts=max(0, args.max_posts),
              session_id=os.environ.get("IG_SESSIONID", ""))
    t = threading.Thread(target=run_job, args=(job,))
    t.start()
    printed = 0
    while t.is_alive() or printed < len(job.log):
        while printed < len(job.log):
            print(job.log[printed], flush=True)
            printed += 1
        time.sleep(1)
    t.join()

    print(f"\nStatus: {job.status}  |  folder: {job.folder}")
    # Partial results still count as success if anything was saved.
    return 0 if job.status == "done" or job.rows else 1


if __name__ == "__main__":
    sys.exit(main())
