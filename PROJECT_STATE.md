# PROJECT_STATE.md — Liveplay

## What this project is
- **Name:** Liveplay
- **What:** PC Python server + native Android (Kotlin) client to browse and play media from PC shared folders over a PC hotspot (LAN). The PC runs the server; the Android app connects over LAN and hands playback to an external player (VLC / MX Player) via intent.
- **Version:** 0.1.0 (MVP scaffold; server smoke-tested locally, Android not built).
- **Date:** 2026-12-21

## Authoritative docs (source of truth)
- **This file (`PROJECT_STATE.md`)** is canonical for project state.
- `README.md` — usage/setup reference.
- `server/config.json` — shared-folder configuration (what the server exposes).
- When documents disagree, this file wins.

## Read in this order
1. `PROJECT_STATE.md` (this file)
2. `README.md`
3. `server/server.py`
4. `server/config.json`
5. `android/app/src/main/java/com/liveplay/app/` (Android client source; not created in this initial scaffold task)
6. `.github/workflows/build-apk.yml`

## Verified / not verified
- `Verified (this session, on this PC):` `python -m py_compile server/server.py` passed. `server/server.py` was started locally with `python server/server.py --config config.json` and responded: `GET /api/info` (200 JSON, name/version/roots), `GET /api/roots` (200, D Drive exists), `GET /api/list?root=D%20Drive&path=` (200, listed D:\ root entries), `GET /api/stream?root=D%20Drive&path=Paste.txt` full read (200, Accept-Ranges: bytes) and Range `bytes=0-9` (206, Content-Range `bytes 0-9/10084`) and suffix `bytes=-10` (206). Path traversal probe `../Windows/win.ini` returned 403. Unknown root returned 404. Server was then stopped.
- `Not verified:` Android APK not built/compiled (no Android SDK/JDK/Gradle on this PC). GitHub Actions workflow not executed. No end-to-end test on a real Android tablet/phone over PC hotspot. No VLC/MX Player intent tested on device. Large-folder performance on real slow tablet not measured.

## Open items (owner: Sadik Pranto)
- Server smoke test passed locally; remaining validation is on-device.
- Confirm `D:\` whole-drive share is acceptable for real use (owner confirmed whole `D:\` earlier; revisit if desired).
- Build the APK via GitHub Actions or Android Studio (no Android SDK on this PC).
- Test on a real tablet over PC hotspot: connect, browse, tap video, confirm VLC/MX Player opens and seeks (Range).

## Decisions locked (2026-12-21, owner: Sadik Pranto)
- Native Android APK (not a web app).
- External player only for playback (VLC / MX Player via `ACTION_VIEW` intent). No in-app player.
- Whole `D:\` shared by default.
- No token/auth (LAN/hotspot only; trusted private network).
- Android minSdk 26 (Android 8+), target/compile 34.
- GitHub Actions workflow included for APK build.
- PC server is Python 3 stdlib only (no pip dependencies), run with `python server.py` on Windows.

## Hard constraints
- **No auth:** anyone on the LAN/hotspot can browse configured shares. Keep the hotspot private; narrow shares in `server/config.json` if needed.
- **Path traversal protection is mandatory:** server must never serve anything outside configured shared roots.
- **HTTP Range support is mandatory:** VLC/MX Player require it for seeking/streaming.
- **No secrets in repo.** No tokens, no credentials.
- **No per-frame / no heavy deps:** server is stdlib-only, single-file, chunked reads (no whole-file loads).
- **Windows-path safe:** config uses Windows paths; server must handle backslashes/realpaths correctly.

## Known issues / notes
- Server binds 0.0.0.0 with no auth by design (owner chose LAN/hotspot-only). `D:\` root is large; first-level listing may be slow on a very slow tablet but is lazy per-folder.
- Android client is source-only in this repo; CI workflow builds debug APK. Gradle wrapper JAR/properties are included for local/CI use; workflow currently uses `gradle/actions/setup-gradle` + `gradle assembleDebug`.

## Single next action
Build the APK (GitHub Actions or Android Studio), install on the tablet, connect to the PC hotspot, set server URL to the PC hotspot IP shown by `server.py` (usually `http://192.168.137.1:8765`), then confirm browsing D:\ and opening a video in VLC/MX Player works end-to-end.