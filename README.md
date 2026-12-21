# Liveplay

Liveplay is a small LAN file browser and video streamer for a Windows PC hotspot. A Python server on your PC shares folders over HTTP, and a native Android app on your tablet/phone browses those folders and hands video playback to an external player (VLC or MX Player).

## How it works

1. Your Windows PC creates a hotspot (or sits on a trusted LAN) and runs the Liveplay server.
2. The Android app connects to the PC's server URL over the LAN.
3. You browse shared folders in the app and tap a media file.
4. The app opens the stream URL in VLC or MX Player (`ACTION_VIEW` intent), which streams directly from the PC. The server supports HTTP Range requests so seeking works.

## PC server setup (Windows)

**Requirements:** Python 3 (stdlib only, no pip packages).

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
   Use that URL in the Android app. (Your actual hotspot IP may differ; check the server banner.)
4. Make sure Windows Firewall allows inbound connections on the configured port (default `8765`) for your private/hotspot network.

## Android app

The Android project lives in `android/`. An APK is **not** prebuilt in this repo. The repo includes a GitHub Actions workflow (`.github/workflows/build-apk.yml`) that builds a debug APK artifact named `liveplay-debug-apk`.

### Option A: Build with GitHub Actions
1. Push this repo to GitHub.
2. Run the **Build Android APK** workflow (Actions tab -> "Build Android APK" -> "Run workflow"), or push a change under `android/`.
3. Download the `liveplay-debug-apk` artifact and install the APK on your tablet/phone.

### Option B: Build with Android Studio
1. Open the `android/` folder in Android Studio.
2. Let Gradle sync, then build a debug APK (Build -> Build Bundle(s) / APK(s) -> Build APK(s)).
3. Install the APK on your device.

### Using the app
1. Install **VLC** or **MX Player** on the tablet/phone (the app uses an external player for playback).
2. Open Liveplay and enter the server URL, e.g. `http://192.168.137.1:8765`.
3. Browse folders and tap a video to open it in VLC/MX Player.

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
    config.json                     # Shared folder configuration
    start-server.bat                # Windows launcher
  android/                          # Native Android (Kotlin) client (scaffold)
  .github/workflows/
    build-apk.yml                   # GitHub Actions workflow to build debug APK
```

## Known limitations

- APK is not prebuilt in this repo (build via GitHub Actions or Android Studio).
- No authentication / no token (private hotspot/LAN only).
- No thumbnails or media metadata extraction.
- External player (VLC/MX Player) required for playback; no in-app player.
- No HTTPS (plain HTTP on LAN).
- No Android SDK/Gradle toolchain bundled in this repo.
- Server was smoke-tested locally on the development PC (py_compile + basic API/Range/traversal checks) but not end-to-end tested with a real tablet over hotspot (see `PROJECT_STATE.md`).