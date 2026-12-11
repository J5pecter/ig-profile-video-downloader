# Instagram Profile Video Downloader (free)

Paste an Instagram **profile link**. The tool will:

1. Download every video on the profile into its own folder:
   ```
   downloads/<username>/
   ├── Reels/              2025-03-01_ABC123.mp4
   ├── Feed Videos/
   ├── Carousel Videos/    2025-02-10_XYZ789_1.mp4, _2.mp4 ...
   ├── IGTV/
   └── <username>_captions.xlsx
   ```
2. Put every caption/description in Excel, with the post link, date, hashtags, mentions, likes, comments, views, duration, location and the saved file name.

Re-running skips videos that are already downloaded, so you can resume an interrupted run.

---

## Option A: on GitHub (no install)

1. Open the repo's **Actions** tab, then **Download Instagram profile videos**, then **Run workflow**.
2. Paste the profile link, optionally set a post limit, and press **Run workflow**.
3. When the run finishes, open it and download the ZIP under **Artifacts**. It holds the folders and the Excel file and is kept for 7 days.

Public repos run Actions for free with no minute limit. Private repos get 2,000 free minutes a month.

**Instagram often blocks GitHub's servers.** If a run says "blocked / rate-limited / login required", add your own session cookie as a repo secret:

- Log in to instagram.com in your browser, press F12, go to **Application**, then **Cookies**, then `https://www.instagram.com`, and copy the `sessionid` value.
- In the repo, go to **Settings**, then **Secrets and variables**, then **Actions**, then **New repository secret**. Name it `IG_SESSIONID` and paste the value.

Treat that cookie like a password: anyone who has it can use your Instagram account. Keep it only as a secret, and never commit it.

## Option B: website on your own PC

Double-click **`run.bat`** (Windows; needs [Python 3](https://www.python.org/downloads/)). Your browser opens at http://127.0.0.1:5000. Paste the link and press **Download**. Files are saved in the `downloads` folder next to the app, and the page has **Open folder** and **Download Excel** buttons.

Mac/Linux:
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Command line: `python cli.py https://www.instagram.com/username/ --max-posts 50`

---

**Limits:** only public profiles work, or private profiles you follow if you add your session cookie. Stories and highlights are not included. Use this tool only for content you own or have permission to download, and follow Instagram's Terms of Use and copyright law.
