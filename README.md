# Liveplay

Liveplay is a small LAN file browser and video streamer for a Windows PC hotspot. A Python server on your PC shares folders over HTTP, and a native Android app on your tablet/phone browses those folders and hands video playback to an external player (VLC or MX Player).

## How it works

1. Your Windows PC creates a hotspot (or sits on a trusted LAN) and runs the Liveplay server.
2. The Android app connects to the PC's server URL over the LAN.
3. You browse shared folders in the app and tap a media file.
4. The app opens the stream URL in VLC or MX Player (`ACTION_VIEW` intent), which streams directly from the PC. The server supports HTTP Range requests so seeking works.

## PC server setup (Windows)

**Requirements:** Python 3 (stdlib only, no pip packages).

### Option A: GUI control panel (Tkinter)

Run the GUI (no extra packages; Tkinter is part of the standard library):

- Double-click `server/start-gui.bat`, **or**
- Open a terminal in `server/` and run:
  ```bat
  python server/gui.py
  ```

The GUI lets you configure shared folders and port, save `server/config.json`, start/stop the server, and shows the hotspot URL (usually `http://192.168.137.1:8765`) plus detected local/LAN URLs. Logs are shown in the window.

### Option B: CLI / batch file

1. Edit `server/config.json` to set the folders you want to share (see [Config reference](#config-reference)). By default it shares the whole `D:\` drive.
2. Start the server:
   - Double-click `server/start-server.bat`, **or**
   - Open a terminal in `server/` and run:
     ```bat
     python server.py
     ```
3. The server prints the URLs it is listening on. On a PC mobile hotspot the address is usually:
   ```
   http://192.168.137.1:8765
   ```
   Use that URL in the Android app. (Your actual hotspot IP may differ; check the server/GUI banner.)
4. Make sure Windows Firewall allows inbound connections on the configured port (default `8765`) for your private/hotspot network.

## Android app

The Android project lives in `android/`. An APK is **not** prebuilt in this repo.

### Option A: Build with GitHub Actions
The workflow `.github/workflows/build-apk.yml` is named **"Build & Release Liveplay"**. It:
- builds a debug Android APK artifact named `liveplay-android-apk` on manual run, push to `main`/`master`, or push of a version tag (`v*`)
- when a version tag like `v0.1.0` is pushed, it also publishes a GitHub Release attaching the APK and a Windows package (`Liveplay-Windows.zip`)

To use it:
1. Push this repo to GitHub.
2. Run the **Build & Release Liveplay** workflow (Actions tab -> "Build & Release Liveplay" -> "Run workflow"), or push to `main`/`master`.
3. Download the `liveplay-android-apk` artifact and install the APK on your tablet/phone. For a release build, push a tag like `v0.1.0` and download assets from the GitHub Release.

### Option B: Build with Android Studio
1. Open the `android/` folder in Android Studio.
2. Let Gradle sync, then build a debug APK (Build -> Build Bundle(s) / APK(s) -> Build APK(s)).
3. Install the APK on your device.

### Using the app
1. Install **VLC** or **MX Player** on the tablet/phone (the app uses an external player for playback).
2. Open Liveplay and enter the server URL, e.g. `http://192.168.137.1:8765`.
3. Browse folders and tap a video to open it in VLC/MX Player.

## Windows GUI package (EXE)

The **Build & Release Liveplay** workflow can also produce a Windows artifact/package named `liveplay-windows` / `Liveplay-Windows.zip` containing `LiveplayServer.exe`, `server.py`, `config.json`, `start-server.bat`, and `RUN-LiveplayServer.txt`.

- `LiveplayServer.exe` is the Tkinter GUI packaged with PyInstaller (onefile) from `server/gui.py`.
- **Python 3 must still be installed and `python` must be available on PATH** because the GUI launches `server.py` as a subprocess. The EXE is a GUI wrapper, not a fully standalone Python runtime bundle.
- Windows Firewall may need to allow inbound connections on port `8765` (or your configured port) on the private/hotspot network.
- You can also run the GUI from source with Python (no PyInstaller needed): `python server/gui.py`.

## Config reference (`server/config.json`)

```json
{
  "host": "0.0.0.0",
  "port": 8765,
  "server_name": "Liveplay",
  "shared_folders": [
    {
      "name": "D Drive",
      "path": "D:\\"
    }
  ]
}
```

- `host`: Interface to bind. `0.0.0.0` listens on all interfaces (needed for hotspot/LAN access).
- `port`: TCP port (default `8765`).
- `server_name`: Display name shown by the server.
- `shared_folders`: List of folders to expose. Each entry needs:
  - `name`: Friendly name shown in the app (used as the `root` id in API calls).
  - `path`: Absolute path on the PC. On Windows use double backslashes in JSON (e.g. `D:\\Movies`).

You can add multiple shared folders:

```json
"shared_folders": [
  { "name": "Movies", "path": "D:\\Movies" },
  { "name": "Shows",  "path": "E:\\Shows" }
]
```

## Security note

- **No authentication.** Liveplay is intended for a private PC hotspot or trusted LAN only. Anyone on the same network can browse the configured shares.
- **Whole `D:\` is shared by default.** Narrow `shared_folders` in `server/config.json` to only the directories you want to expose.
- **Path traversal is blocked** by the server: requests cannot escape outside the configured shared roots.
- Do not expose this server to the public internet.

## Project layout

```
Liveplay/
  PROJECT_STATE.md                  # Canonical project state / handoff
  README.md                         # This file
  server/
    server.py                       # Python 3 stdlib HTTP server (browse + stream)
    gui.py                          # Tkinter GUI control panel (configure/start/stop server)
    config.json                     # Shared folder configuration
    start-server.bat                # Windows launcher (CLI server)
    start-gui.bat                   # Windows launcher (GUI)
  android/                          # Native Android (Kotlin) client (scaffold)
  .github/workflows/
    build-apk.yml                   # Build & Release Liveplay workflow (APK + Windows package)
```

## Known limitations

- APK is not prebuilt in this repo (build via GitHub Actions or Android Studio).
- No authentication / no token (private hotspot/LAN only).
- No thumbnails or media metadata extraction.
- External player (VLC/MX Player) required for playback; no in-app player.
- No HTTPS (plain HTTP on LAN).
- No Android SDK/Gradle toolchain bundled in this repo.
- Server was smoke-tested locally on the development PC (py_compile + basic API/Range/traversal checks) but not end-to-end tested with a real tablet over hotspot (see `PROJECT_STATE.md`).
- Tkinter GUI (`server/gui.py`) and the Windows package were added but not runtime-tested; the GUI window was not launched in this session.
- PyInstaller EXE was not built/tested locally (PyInstaller is installed on the dev PC, but no build was run).
- The updated GitHub Actions "Build & Release Liveplay" workflow / release publishing has not been executed on GitHub.
- The Windows EXE/GUI package requires Python 3 installed and `python` available on PATH because it launches `server.py`; this was not validated end-to-end.