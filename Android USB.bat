@echo off
cd /d "%~dp0"
if not exist "data\lock.json" (
    echo Enable desk encryption in Settings before connecting your phone.
    pause
    exit /b 1
)
where adb >nul 2>nul
if errorlevel 1 (
    echo Install Android SDK platform tools and add adb to PATH.
    pause
    exit /b 1
)
adb reverse --no-rebind tcp:8765 tcp:8765
if errorlevel 1 (
    echo Check the USB connection and the authorisation prompt on your phone.
    pause
    exit /b 1
)
echo Open http://127.0.0.1:8765 in Android Chrome. Keep the PC app running.
echo Press any key to disconnect.
pause >nul
adb reverse --remove tcp:8765
