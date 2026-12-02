@echo off
REM One-time setup for YouDownload on Windows.
echo Installing/updating yt-dlp...
python -m pip install -U -r requirements.txt
echo.
where ffmpeg >nul 2>nul
if %errorlevel%==0 (
    echo ffmpeg found on PATH. All set.
) else (
    echo ffmpeg not found on PATH. Installing with winget...
    winget install --id=Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
    echo.
    echo If winget is unavailable, download ffmpeg from https://www.gyan.dev/ffmpeg/builds/
    echo and add its bin folder to PATH, or YouDownload will auto-detect the winget copy.
)
echo.
echo Setup complete. Launch the app by double-clicking YouDownload.pyw
pause
