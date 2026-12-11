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

## Option A: start it from GitHub, download on your own PC

Instagram blocks cloud servers (GitHub, Cloudflare, Supabase, AWS...), and it even logs out sessions used from them. So the workflow runs on a **self-hosted GitHub runner on your own PC**, which downloads over your home internet connection.

**One-time setup:** download the [GitHub Actions runner](https://github.com/actions/runner/releases) for your OS. Then register it in **Settings**, then **Actions**, then **Runners**, then **New self-hosted runner**, and give it the label `ig-downloader`.

**Each time:**
1. Start the runner on your PC (`run.cmd` in the runner folder) and leave the window open.
2. Open the repo's **Actions** tab, then **Download Instagram profile videos**, then **Run workflow**.
3. Paste the profile link. Optionally set a post limit and the folder on your PC to save into, then press **Run workflow**.
4. The videos and Excel file are saved on your PC in that folder. **Upload ZIP** is off by default, because ZIP uploads on a public repo can be downloaded by anyone.

Self-hosted runs use no GitHub Actions minutes, so this is free.

**Public repo safety:** in **Settings**, then **Actions**, then **General**, set **Approval for running fork pull request workflows** to "Require approval for all external contributors". Never approve a pull request from someone you don't trust, because its code would run on your PC.

An `IG_SESSIONID` secret is optional and usually not needed from a home connection.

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
