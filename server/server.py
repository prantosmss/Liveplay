#!/usr/bin/env python3
"""Liveplay - simple LAN file browser + media streamer.

Stdlib-only Python 3 HTTP server. Serves a JSON API for browsing configured
shared folders and streaming files with HTTP Range support (required for
VLC/MX Player seeking).

Run:
    python server.py [--config config.json]
"""

from __future__ import annotations

import argparse
import html
import json
import mimetypes
import os
import posixpath
import socket
import sys
import traceback
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import ThreadingMixIn
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlparse

VERSION = "0.1.0"
DEFAULT_CONFIG_NAME = "config.json"
CHUNK_SIZE = 64 * 1024


def load_config(config_path: str) -> Dict[str, Any]:
    """Load and validate config JSON."""
    if not os.path.isfile(config_path):
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)
    if not isinstance(config, dict):
        raise ValueError("Config must be a JSON object")
    shared = config.get("shared_folders")
    if not isinstance(shared, list) or len(shared) == 0:
        raise ValueError("Config 'shared_folders' must be a non-empty list")
    for i, entry in enumerate(shared):
        if not isinstance(entry, dict):
            raise ValueError(f"shared_folders[{i}] must be an object")
        name = entry.get("name")
        path = entry.get("path")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"shared_folders[{i}] missing non-empty 'name'")
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"shared_folders[{i}] missing non-empty 'path'")
    # Defaults
    config.setdefault("host", "0.0.0.0")
    config.setdefault("port", 8765)
    config.setdefault("server_name", "Liveplay")
    port = config["port"]
    if not isinstance(port, int) or port <= 0 or port > 65535:
        raise ValueError("Config 'port' must be an integer between 1 and 65535")
    host = config["host"]
    if not isinstance(host, str) or not host.strip():
        raise ValueError("Config 'host' must be a non-empty string")
    return config


def resolve_roots(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Resolve shared folder roots to real paths."""
    roots: List[Dict[str, Any]] = []
    seen_names: set = set()
    for entry in config["shared_folders"]:
        name = entry["name"].strip()
        raw_path = entry["path"]
        if name in seen_names:
            raise ValueError(f"Duplicate shared folder name: {name!r}")
        seen_names.add(name)
        # Normalize and resolve the configured root path.
        expanded = os.path.expanduser(raw_path)
        abs_path = os.path.abspath(expanded)
        real_path = os.path.realpath(abs_path)
        exists = os.path.isdir(real_path)
        roots.append(
            {
                "name": name,
                "path": raw_path,
                "abs_path": abs_path,
                "real_path": real_path,
                "exists": exists,
            }
        )
    return roots


def get_root(roots: List[Dict[str, Any]], name: str) -> Optional[Dict[str, Any]]:
    for root in roots:
        if root["name"] == name:
            return root
    return None


def safe_resolve(root_real_path: str, rel_path: str) -> str:
    """Resolve rel_path under root_real_path and ensure it does not escape.

    Raises PermissionError on traversal/escape attempts.
    Returns the resolved real path on success.
    """
    if rel_path is None:
        rel_path = ""
    # Disallow NUL bytes (can truncate paths in some C layers).
    if "\x00" in rel_path:
        raise PermissionError("Invalid path")

    # Treat empty / '.' as the root itself.
    cleaned = rel_path.strip()
    if cleaned in ("", "."):
        return root_real_path

    # Reject absolute paths (POSIX or Windows drive/UNC).
    if os.path.isabs(cleaned) or posixpath.isabs(cleaned):
        raise PermissionError("Absolute paths are not allowed")
    # Reject Windows drive-letter relative forms like C:foo and UNC.
    drive, _ = os.path.splitdrive(cleaned)
    if drive:
        raise PermissionError("Drive-prefixed paths are not allowed")
    if cleaned.startswith("\\\\") or cleaned.startswith("//"):
        raise PermissionError("UNC paths are not allowed")

    # Normalize separators and join.
    # Convert forward slashes to os separator for consistency, then normalize.
    normalized_rel = os.path.normpath(cleaned)
    # After normpath, a leading '..' means escape.
    if normalized_rel == ".." or normalized_rel.startswith(".." + os.sep):
        raise PermissionError("Path traversal is not allowed")

    candidate = os.path.join(root_real_path, normalized_rel)
    resolved = os.path.realpath(candidate)

    # Ensure resolved is root or inside root.
    root_norm = root_real_path
    # Use commonpath for a robust containment check.
    try:
        common = os.path.commonpath([root_norm, resolved])
    except ValueError:
        # Different drives on Windows, or other mismatch.
        raise PermissionError("Path escapes shared root")
    if common != root_norm:
        raise PermissionError("Path escapes shared root")
    return resolved


def json_bytes(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")


def guess_mime(path: str) -> str:
    mime, _ = mimetypes.guess_type(path)
    return mime or "application/octet-stream"


def sanitize_filename(name: str) -> str:
    """Sanitize a filename for use in Content-Disposition."""
    # Keep it simple: drop control chars and quotes/backslashes.
    cleaned = []
    for ch in name:
        if ord(ch) < 32 or ord(ch) == 127 or ch in ('"', "\\"):
            cleaned.append("_")
        else:
            cleaned.append(ch)
    result = "".join(cleaned).strip()
    return result or "download"


def parse_range_header(range_header: str, size: int) -> Tuple[int, int]:
    """Parse a single HTTP Range header. Returns (start, end) inclusive.

    Raises ValueError for invalid/unsupported ranges.
    """
    if not range_header.startswith("bytes="):
        raise ValueError("Unsupported range unit")
    spec = range_header[len("bytes="):].strip()
    # We only support a single range.
    if "," in spec:
        raise ValueError("Multiple ranges not supported")
    if "-" not in spec:
        raise ValueError("Malformed range")
    start_str, end_str = spec.split("-", 1)
    start_str = start_str.strip()
    end_str = end_str.strip()

    if start_str == "":
        # Suffix range: bytes=-N (last N bytes)
        if end_str == "":
            raise ValueError("Malformed range")
        suffix_len = int(end_str)
        if suffix_len <= 0:
            raise ValueError("Invalid suffix length")
        if suffix_len >= size:
            return (0, size - 1)
        return (size - suffix_len, size - 1)

    start = int(start_str)
    if start < 0:
        raise ValueError("Invalid range start")
    if end_str == "":
        end = size - 1
    else:
        end = int(end_str)
        if end < 0:
            raise ValueError("Invalid range end")
    if start >= size:
        raise ValueError("Range start beyond file size")
    if end >= size:
        end = size - 1
    if start > end:
        raise ValueError("Range start after end")
    return (start, end)


def get_local_ips() -> List[str]:
    """Best-effort local IPv4 address enumeration."""
    ips: List[str] = []
    # Method 1: hostname resolution
    try:
        hostname = socket.gethostname()
        _name, _aliases, addrs = socket.gethostbyname_ex(hostname)
        for addr in addrs:
            if addr and addr not in ips and not addr.startswith("127."):
                ips.append(addr)
    except Exception:
        pass
    # Method 2: UDP socket to discover default route IP (no traffic sent)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            addr = s.getsockname()[0]
            if addr and addr not in ips and not addr.startswith("127."):
                ips.append(addr)
        finally:
            s.close()
    except Exception:
        pass
    if "127.0.0.1" not in ips:
        ips.append("127.0.0.1")
    return ips


def format_mtime(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    except Exception:
        return ""


class LiveplayHandler(BaseHTTPRequestHandler):
    """HTTP request handler for Liveplay."""

    server_version = "Liveplay/" + VERSION
    sys_version = ""

    # These are set on the server instance.
    server_config: Dict[str, Any] = {}
    roots: List[Dict[str, Any]] = []

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep default-style logging but prefix with timestamp.
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        message = fmt % args
        sys.stdout.write(f"[{ts}] {self.address_string()} - {message}\n")
        sys.stdout.flush()

    def _send_json(self, status: int, payload: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        body = json_bytes(payload)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status: int, html_text: str) -> None:
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _get_query(self) -> Dict[str, str]:
        parsed = urlparse(self.path)
        raw = parse_qs(parsed.query, keep_blank_values=True)
        out: Dict[str, str] = {}
        for k, v in raw.items():
            # Take the first value.
            out[k] = v[0] if v else ""
        return out

    def _get_path_only(self) -> str:
        return urlparse(self.path).path

    def do_GET(self) -> None:  # noqa: N802 (stdlib name)
        try:
            path = self._get_path_only()
            if path in ("/", "/index.html"):
                self._handle_index()
                return
            if path == "/api/info":
                self._handle_info()
                return
            if path == "/api/roots":
                self._handle_roots()
                return
            if path == "/api/list":
                self._handle_list()
                return
            if path == "/api/stream" or path == "/api/file":
                self._handle_stream(head_only=False)
                return
            self._send_error_json(HTTPStatus.NOT_FOUND, "not found")
        except BrokenPipeError:
            # Client disconnected; ignore quietly.
            return
        except ConnectionResetError:
            return
        except ConnectionAbortedError:
            return
        except Exception as exc:
            # Log unexpected error, return 500 JSON.
            sys.stderr.write(f"[ERROR] Unhandled exception: {exc}\n")
            traceback.print_exc()
            try:
                self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "internal server error")
            except Exception:
                pass

    def do_HEAD(self) -> None:  # noqa: N802
        # Minimal HEAD support for stream/file endpoints (useful for some players).
        try:
            path = self._get_path_only()
            if path == "/api/stream" or path == "/api/file":
                self._handle_stream(head_only=True)
                return
            # For other routes, respond like GET but without body where easy.
            if path in ("/", "/index.html"):
                body = self._index_html().encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return
            if path in ("/api/info", "/api/roots", "/api/list"):
                # Simple: return 200 with JSON content-type, no body length guess work.
                # Easiest correct approach is to compute the same body.
                self.do_GET()
                return
            self.send_response(HTTPStatus.NOT_FOUND)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            body = json_bytes({"error": "not found"})
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception:
            try:
                self.send_response(HTTPStatus.INTERNAL_SERVER_ERROR)
                self.end_headers()
            except Exception:
                pass

    def _index_html(self) -> str:
        cfg = self.server_config
        server_name = html.escape(str(cfg.get("server_name", "Liveplay")))
        roots = self.roots
        rows = []
        for r in roots:
            exists = "yes" if r.get("exists") else "NO (missing)"
            rows.append(
                "<tr>"
                f"<td>{html.escape(r['name'])}</td>"
                f"<td><code>{html.escape(str(r['path']))}</code></td>"
                f"<td>{exists}</td>"
                "</tr>"
            )
        rows_html = "\n".join(rows) if rows else "<tr><td colspan='3'>(none)</td></tr>"
        return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{server_name}</title>
  <style>
    body {{ font-family: sans-serif; margin: 24px; line-height: 1.4; }}
    code {{ background: #f4f4f4; padding: 2px 4px; }}
    table {{ border-collapse: collapse; margin-top: 8px; }}
    td, th {{ border: 1px solid #ccc; padding: 6px 10px; text-align: left; }}
    th {{ background: #f7f7f7; }}
  </style>
</head>
<body>
  <h1>{server_name}</h1>
  <p>Status: <strong>running</strong> (version {html.escape(VERSION)})</p>

  <h2>Shared folders</h2>
  <table>
    <thead><tr><th>Name</th><th>Path</th><th>Exists</th></tr></thead>
    <tbody>
      {rows_html}
    </tbody>
  </table>

  <h2>API endpoints</h2>
  <ul>
    <li><code>GET /api/info</code> - server info</li>
    <li><code>GET /api/roots</code> - configured shared roots</li>
    <li><code>GET /api/list?root=&lt;name&gt;&amp;path=&lt;rel&gt;</code> - list directory entries</li>
    <li><code>GET /api/stream?root=&lt;name&gt;&amp;path=&lt;rel&gt;</code> - stream a file (supports Range)</li>
    <li><code>GET /api/file?root=&lt;name&gt;&amp;path=&lt;rel&gt;</code> - alias for stream</li>
  </ul>

  <p>This server has no authentication and is intended for private hotspot/LAN use only.</p>
</body>
</html>"""

    def _handle_index(self) -> None:
        self._send_html(HTTPStatus.OK, self._index_html())

    def _handle_info(self) -> None:
        cfg = self.server_config
        self._send_json(
            HTTPStatus.OK,
            {
                "name": cfg.get("server_name", "Liveplay"),
                "version": VERSION,
                "roots": [r["name"] for r in self.roots],
            },
        )

    def _handle_roots(self) -> None:
        data = []
        for r in self.roots:
            data.append(
                {
                    "name": r["name"],
                    "path": r["path"],
                    "exists": bool(r.get("exists")),
                }
            )
        self._send_json(HTTPStatus.OK, data)

    def _handle_list(self) -> None:
        query = self._get_query()
        root_name = query.get("root", "")
        rel_path = query.get("path", "")

        if not root_name:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "missing required query parameter: root")
            return

        root = get_root(self.roots, root_name)
        if root is None:
            self._send_error_json(HTTPStatus.NOT_FOUND, f"unknown root: {root_name}")
            return

        root_real = root["real_path"]
        if not os.path.isdir(root_real):
            self._send_error_json(HTTPStatus.NOT_FOUND, f"root path is not available: {root['path']}")
            return

        try:
            resolved = safe_resolve(root_real, rel_path)
        except PermissionError as exc:
            self._send_error_json(HTTPStatus.FORBIDDEN, str(exc))
            return

        if not os.path.exists(resolved):
            self._send_error_json(HTTPStatus.NOT_FOUND, "path not found")
            return
        if not os.path.isdir(resolved):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "path is not a directory")
            return

        entries: List[Dict[str, Any]] = []
        try:
            with os.scandir(resolved) as it:
                for entry in it:
                    try:
                        name = entry.name
                        # Skip hidden system junction artifacts? No - show what exists.
                        is_dir = entry.is_dir(follow_symlinks=False)
                        is_file = entry.is_file(follow_symlinks=False)
                        if is_dir:
                            entries.append(
                                {
                                    "name": name,
                                    "type": "dir",
                                    "size": None,
                                    "mtime": int(entry.stat(follow_symlinks=False).st_mtime),
                                    "ext": "",
                                }
                            )
                        elif is_file:
                            st = entry.stat(follow_symlinks=False)
                            _, ext = os.path.splitext(name)
                            ext_clean = ext.lower().lstrip(".")
                            entries.append(
                                {
                                    "name": name,
                                    "type": "file",
                                    "size": int(st.st_size),
                                    "mtime": int(st.st_mtime),
                                    "ext": ext_clean,
                                }
                            )
                        else:
                            # Skip symlinks/other special entries for safety/simplicity.
                            continue
                    except (PermissionError, OSError):
                        # Skip entries we cannot stat.
                        continue
        except PermissionError:
            self._send_error_json(HTTPStatus.FORBIDDEN, "permission denied")
            return
        except FileNotFoundError:
            self._send_error_json(HTTPStatus.NOT_FOUND, "path not found")
            return
        except OSError as exc:
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"failed to list directory: {exc}")
            return

        # Sort: dirs first, then files, case-insensitive by name.
        entries.sort(key=lambda e: (0 if e["type"] == "dir" else 1, e["name"].casefold()))

        # Return the normalized relative path (for client display) as posix-style.
        # Compute rel path from root_real to resolved for consistency.
        if os.path.commonpath([root_real, resolved]) == root_real:
            rel_norm = os.path.relpath(resolved, root_real)
        else:
            rel_norm = ""
        if rel_norm == ".":
            rel_norm = ""
        rel_norm = rel_norm.replace("\\", "/")

        self._send_json(
            HTTPStatus.OK,
            {
                "root": root_name,
                "path": rel_norm,
                "entries": entries,
            },
        )

    def _handle_stream(self, head_only: bool) -> None:
        query = self._get_query()
        root_name = query.get("root", "")
        rel_path = query.get("path", "")

        if not root_name:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "missing required query parameter: root")
            return
        if not rel_path:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "missing required query parameter: path")
            return

        root = get_root(self.roots, root_name)
        if root is None:
            self._send_error_json(HTTPStatus.NOT_FOUND, f"unknown root: {root_name}")
            return

        root_real = root["real_path"]
        if not os.path.isdir(root_real):
            self._send_error_json(HTTPStatus.NOT_FOUND, f"root path is not available: {root['path']}")
            return

        try:
            resolved = safe_resolve(root_real, rel_path)
        except PermissionError as exc:
            self._send_error_json(HTTPStatus.FORBIDDEN, str(exc))
            return

        if not os.path.exists(resolved):
            self._send_error_json(HTTPStatus.NOT_FOUND, "file not found")
            return
        if not os.path.isfile(resolved):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "path is not a file")
            return

        try:
            file_size = os.path.getsize(resolved)
        except OSError as exc:
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"cannot stat file: {exc}")
            return

        range_header = self.headers.get("Range")
        status = HTTPStatus.OK
        start = 0
        end = file_size - 1 if file_size > 0 else 0
        length = file_size

        if range_header:
            try:
                start, end = parse_range_header(range_header, file_size)
                length = end - start + 1
                status = HTTPStatus.PARTIAL_CONTENT
            except ValueError:
                # Invalid range -> 416
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Range", f"bytes */{file_size}")
                body = json_bytes({"error": "invalid range", "size": file_size})
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not head_only:
                    self.wfile.write(body)
                return

        content_type = guess_mime(resolved)
        filename = os.path.basename(resolved)
        safe_name = sanitize_filename(filename)
        # Also provide a UTF-8 filename* parameter for non-ASCII names.
        quoted = quote(filename, safe="")

        try:
            f = open(resolved, "rb")
        except PermissionError:
            self._send_error_json(HTTPStatus.FORBIDDEN, "permission denied")
            return
        except OSError as exc:
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"cannot open file: {exc}")
            return

        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header(
                "Content-Disposition",
                f"inline; filename=\"{safe_name}\"; filename*=UTF-8''{quoted}",
            )
            self.send_header("Cache-Control", "no-store")
            # Allow simple cross-origin reads (handy for debugging in browser).
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            if head_only:
                return

            if file_size == 0:
                return

            f.seek(start)
            remaining = length
            while remaining > 0:
                to_read = CHUNK_SIZE if remaining > CHUNK_SIZE else remaining
                chunk = f.read(to_read)
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Client disconnected mid-stream; ignore.
            return
        finally:
            try:
                f.close()
            except Exception:
                pass


class ThreadingHTTPServerWithConfig(ThreadingHTTPServer):
    """Threading HTTP server carrying Liveplay config and roots."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int], handler_cls: type, config: Dict[str, Any], roots: List[Dict[str, Any]]):
        super().__init__(server_address, handler_cls)
        self.server_config = config
        self.roots = roots


def make_handler(config: Dict[str, Any], roots: List[Dict[str, Any]]) -> type:
    """Create a handler subclass bound to config/roots."""

    class BoundHandler(LiveplayHandler):
        pass

    BoundHandler.server_config = config
    BoundHandler.roots = roots
    return BoundHandler


def print_banner(config: Dict[str, Any], roots: List[Dict[str, Any]], host: str, port: int) -> None:
    name = config.get("server_name", "Liveplay")
    print("=" * 60)
    print(f"{name} v{VERSION}")
    print("=" * 60)
    print(f"Config host: {host}")
    print(f"Config port: {port}")
    print("")
    print("Shared folders:")
    for r in roots:
        status = "OK" if r["exists"] else "MISSING (path not found)"
        print(f"  - {r['name']}: {r['path']}")
        print(f"      resolved: {r['real_path']} [{status}]")
    print("")
    print("Listen URLs:")
    # Show localhost always.
    print(f"  http://127.0.0.1:{port}")
    # Show detected local IPs.
    for ip in get_local_ips():
        if ip == "127.0.0.1":
            continue
        print(f"  http://{ip}:{port}")
    print("")
    print("On PC hotspot the address is usually:")
    print(f"  http://192.168.137.1:{port}")
    print("")
    print("API endpoints:")
    print("  GET /api/info")
    print("  GET /api/roots")
    print("  GET /api/list?root=<name>&path=<rel>")
    print("  GET /api/stream?root=<name>&path=<rel>")
    print("  GET /api/file?root=<name>&path=<rel>  (alias)")
    print("")
    print("Security: no auth. Intended for private hotspot/LAN only.")
    print("Press Ctrl+C to stop.")
    print("=" * 60)
    sys.stdout.flush()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Liveplay LAN file server")
    parser.add_argument(
        "--config",
        default=None,
        help=f"Path to config JSON (default: {DEFAULT_CONFIG_NAME} next to server.py)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    # Ensure mimetypes knows common video types on Windows.
    mimetypes.init()
    for ext, mime in [
        (".mkv", "video/x-matroska"),
        (".mp4", "video/mp4"),
        (".m4v", "video/x-m4v"),
        (".mov", "video/quicktime"),
        (".avi", "video/x-msvideo"),
        (".webm", "video/webm"),
        (".ts", "video/mp2t"),
        (".m2ts", "video/mp2t"),
        (".mp3", "audio/mpeg"),
        (".flac", "audio/flac"),
        (".m4a", "audio/mp4"),
        (".aac", "audio/aac"),
        (".wav", "audio/wav"),
        (".srt", "application/x-subrip"),
        (".vtt", "text/vtt"),
        (".ass", "text/plain"),
        (".ssa", "text/plain"),
    ]:
        mimetypes.add_type(mime, ext)

    args = parse_args(argv)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = args.config or os.path.join(script_dir, DEFAULT_CONFIG_NAME)
    config_path = os.path.abspath(config_path)

    try:
        config = load_config(config_path)
    except Exception as exc:
        print(f"ERROR: Failed to load config '{config_path}': {exc}", file=sys.stderr)
        return 1

    try:
        roots = resolve_roots(config)
    except Exception as exc:
        print(f"ERROR: Invalid shared_folders config: {exc}", file=sys.stderr)
        return 1

    host = config.get("host", "0.0.0.0")
    port = int(config.get("port", 8765))

    handler_cls = make_handler(config, roots)

    try:
        server = ThreadingHTTPServerWithConfig((host, port), handler_cls, config, roots)
    except OSError as exc:
        print(f"ERROR: Could not start server on {host}:{port}: {exc}", file=sys.stderr)
        return 1

    print_banner(config, roots, host, port)

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        try:
            server.server_close()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
