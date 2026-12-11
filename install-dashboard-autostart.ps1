# Starts the dashboard server (no window) every time you log in to Windows.
# Open it any time at http://127.0.0.1:5000/dashboard
# Undo: delete "IG Downloader Dashboard" from shell:startup
$dir = 'D:\AAAA\Downloader Web IG'
$startup = [Environment]::GetFolderPath('Startup')
$ws = New-Object -ComObject WScript.Shell

$s = $ws.CreateShortcut((Join-Path $startup 'IG Downloader Dashboard.lnk'))
$s.TargetPath = "$dir\.venv\Scripts\pythonw.exe"
$s.Arguments = '"D:\AAAA\Downloader Web IG\app.py" --no-browser'
$s.WorkingDirectory = $dir
$s.Description = 'Local dashboard for the Instagram downloader (http://127.0.0.1:5000/dashboard)'
$s.Save()
"Created startup shortcut: $(Join-Path $startup 'IG Downloader Dashboard.lnk')"

# Desktop shortcut that opens the dashboard in your browser.
$d = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'IG Dashboard.url'))
$d.TargetPath = 'http://127.0.0.1:5000/dashboard'
$d.Save()
"Created desktop shortcut: IG Dashboard"
