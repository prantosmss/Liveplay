"""
Liveplay PC control panel (Tkinter, stdlib only).

Run:
    python server/gui.py
"""

from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk


DEFAULT_CONFIG: Dict[str, Any] = {
    "host": "0.0.0.0",
    "port": 8765,
    "server_name": "Liveplay",
    "shared_folders": [{"name": "D Drive", "path": "D:\\"}],
}


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_server_dir() -> Path:
    return app_dir()


def get_config_path() -> Path:
    return get_server_dir() / "config.json"


def load_config_file(path: Path) -> Dict[str, Any]:
    """Load config from disk. Returns a config dict (with defaults merged).

    Raises on unrecoverable parse errors so caller can decide how to handle.
    """
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Config must be a JSON object")
    # Merge defaults for required keys, but preserve unknown keys.
    config = dict(DEFAULT_CONFIG)
    config.update(data)
    # Normalize shared_folders to a clean list of dicts.
    shared = config.get("shared_folders")
    if not isinstance(shared, list):
        shared = []
    cleaned: List[Dict[str, str]] = []
    for entry in shared:
        if isinstance(entry, dict):
            name = str(entry.get("name", "")).strip()
            p = str(entry.get("path", "")).strip()
            if name or p:
                cleaned.append({"name": name, "path": p})
    config["shared_folders"] = cleaned
    # Normalize port/host/name types loosely; validation happens on save/start.
    try:
        config["port"] = int(config.get("port", DEFAULT_CONFIG["port"]))
    except Exception:
        config["port"] = DEFAULT_CONFIG["port"]
    host = config.get("host", DEFAULT_CONFIG["host"])
    config["host"] = host if isinstance(host, str) and host.strip() else DEFAULT_CONFIG["host"]
    name = config.get("server_name", DEFAULT_CONFIG["server_name"])
    config["server_name"] = name if isinstance(name, str) and name.strip() else DEFAULT_CONFIG["server_name"]
    return config


def save_config_file(path: Path, config: Dict[str, Any]) -> None:
    path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def detect_local_ips() -> List[str]:
    """Best-effort local IP detection. Returns a de-duplicated list."""
    ips: List[str] = []

    def add(ip: str) -> None:
        if ip and ip not in ips and not ip.startswith("127."):
            ips.append(ip)

    # UDP connect trick (no packets sent) to find the default route IP.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            add(s.getsockname()[0])
    except Exception:
        pass

    # Hostname lookup.
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, family=socket.AF_INET):
            add(info[4][0])
    except Exception:
        pass

    return ips


class LiveplayGUI:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Liveplay Server")
        self.root.minsize(720, 560)

        self.server_dir = get_server_dir()
        self.config_path = get_config_path()
        self.server_py = self.server_dir / "server.py"

        # Preserve unknown top-level keys across saves.
        self.config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self.shared_folders: List[Dict[str, str]] = list(DEFAULT_CONFIG["shared_folders"])

        self.process: Optional[subprocess.Popen[str]] = None
        self.log_queue: "queue.Queue[str]" = queue.Queue()
        self.reader_thread: Optional[threading.Thread] = None

        self._build_ui()
        self._load_initial_config()
        self._refresh_urls()
        self._poll_log_queue()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- UI ----------

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(4, weight=1)

        # Header / status
        header = ttk.Frame(main)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="Liveplay PC Control Panel", font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.status_var = tk.StringVar(value="Stopped")
        self.status_label = ttk.Label(header, textvariable=self.status_var, font=("Segoe UI", 11, "bold"))
        self.status_label.grid(row=0, column=1, sticky="e")
        self._set_status("Stopped")

        # Config row: port
        config_frame = ttk.LabelFrame(main, text="Server config", padding=10)
        config_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        config_frame.columnconfigure(3, weight=1)

        ttk.Label(config_frame, text="Port:").grid(row=0, column=0, sticky="w")
        self.port_var = tk.StringVar(value=str(DEFAULT_CONFIG["port"]))
        self.port_entry = ttk.Entry(config_frame, textvariable=self.port_var, width=10)
        self.port_entry.grid(row=0, column=1, sticky="w", padx=(6, 16))
        self.port_var.trace_add("write", lambda *_: self._refresh_urls())

        ttk.Label(config_frame, text="Config file:").grid(row=0, column=2, sticky="w")
        self.config_path_var = tk.StringVar(value=str(self.config_path))
        ttk.Label(config_frame, textvariable=self.config_path_var, foreground="#555555").grid(
            row=0, column=3, sticky="w"
        )

        # Shared folders
        folders_frame = ttk.LabelFrame(main, text="Shared folders", padding=10)
        folders_frame.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        folders_frame.columnconfigure(0, weight=1)
        folders_frame.rowconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)

        columns = ("name", "path")
        self.folders_tree = ttk.Treeview(folders_frame, columns=columns, show="headings", height=6, selectmode="browse")
        self.folders_tree.heading("name", text="Name")
        self.folders_tree.heading("path", text="Path")
        self.folders_tree.column("name", width=180, anchor="w")
        self.folders_tree.column("path", width=480, anchor="w")
        self.folders_tree.grid(row=0, column=0, sticky="nsew")

        tree_scroll = ttk.Scrollbar(folders_frame, orient="vertical", command=self.folders_tree.yview)
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self.folders_tree.configure(yscrollcommand=tree_scroll.set)

        folder_btns = ttk.Frame(folders_frame)
        folder_btns.grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Button(folder_btns, text="Add Folder...", command=self.add_folder).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(folder_btns, text="Remove Selected", command=self.remove_selected_folder).grid(row=0, column=1)

        # URLs / controls
        controls_frame = ttk.LabelFrame(main, text="Run", padding=10)
        controls_frame.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        controls_frame.columnconfigure(1, weight=1)

        ttk.Label(controls_frame, text="Hotspot URL (usual):", font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.hotspot_url_var = tk.StringVar(value="http://192.168.137.1:8765")
        ttk.Label(
            controls_frame,
            textvariable=self.hotspot_url_var,
            font=("Segoe UI", 11, "bold"),
            foreground="#0a5a0a",
        ).grid(row=0, column=1, sticky="w", padx=(8, 0))

        ttk.Label(controls_frame, text="Detected:").grid(row=1, column=0, sticky="nw", pady=(4, 0))
        self.detected_url_var = tk.StringVar(value="")
        ttk.Label(controls_frame, textvariable=self.detected_url_var, foreground="#333333").grid(
            row=1, column=1, sticky="w", padx=(8, 0), pady=(4, 0)
        )

        btns = ttk.Frame(controls_frame)
        btns.grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.save_btn = ttk.Button(btns, text="Save Config", command=self.save_config)
        self.save_btn.grid(row=0, column=0, padx=(0, 6))
        self.start_btn = ttk.Button(btns, text="Start Server", command=self.start_server)
        self.start_btn.grid(row=0, column=1, padx=(0, 6))
        self.stop_btn = ttk.Button(btns, text="Stop Server", command=self.stop_server, state="disabled")
        self.stop_btn.grid(row=0, column=2, padx=(0, 6))
        ttk.Button(btns, text="Refresh URLs", command=self._refresh_urls).grid(row=0, column=3)

        # Log
        log_frame = ttk.LabelFrame(main, text="Server log", padding=10)
        log_frame.grid(row=4, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)

        self.log_text = scrolledtext.ScrolledText(log_frame, height=14, wrap="word", state="disabled")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_text.configure(font=("Consolas", 9))

    # ---------- Config ----------

    def _load_initial_config(self) -> None:
        if not self.config_path.exists():
            self.config = dict(DEFAULT_CONFIG)
            self.shared_folders = [dict(x) for x in DEFAULT_CONFIG["shared_folders"]]
            self._apply_config_to_ui()
            self._log(f"Config not found at {self.config_path}. Loaded defaults (not saved).")
            return
        try:
            self.config = load_config_file(self.config_path)
            self.shared_folders = [dict(x) for x in self.config.get("shared_folders", [])]
            self._apply_config_to_ui()
            self._log(f"Loaded config from {self.config_path}")
        except Exception as e:
            self.config = dict(DEFAULT_CONFIG)
            self.shared_folders = [dict(x) for x in DEFAULT_CONFIG["shared_folders"]]
            self._apply_config_to_ui()
            messagebox.showerror("Config error", f"Could not load config:\n{e}\n\nDefaults loaded.")
            self._log(f"ERROR loading config: {e}. Defaults loaded.")

    def _apply_config_to_ui(self) -> None:
        self.port_var.set(str(self.config.get("port", DEFAULT_CONFIG["port"])))
        self._refresh_folders_tree()
        self._refresh_urls()

    def _refresh_folders_tree(self) -> None:
        for item in self.folders_tree.get_children():
            self.folders_tree.delete(item)
        for idx, entry in enumerate(self.shared_folders):
            name = str(entry.get("name", ""))
            path = str(entry.get("path", ""))
            self.folders_tree.insert("", "end", iid=str(idx), values=(name, path))

    def _ui_to_config(self) -> Dict[str, Any]:
        """Build a config dict from UI, preserving unknown top-level keys."""
        config = dict(self.config)  # preserve unknown keys
        config["host"] = str(self.config.get("host", DEFAULT_CONFIG["host"])) or DEFAULT_CONFIG["host"]
        config["server_name"] = (
            str(self.config.get("server_name", DEFAULT_CONFIG["server_name"])) or DEFAULT_CONFIG["server_name"]
        )
        port_text = self.port_var.get().strip()
        config["port"] = int(port_text)  # may raise ValueError; caller validates
        config["shared_folders"] = [dict(x) for x in self.shared_folders]
        return config

    def _validate_config(self, config: Dict[str, Any]) -> List[str]:
        errors: List[str] = []
        port = config.get("port")
        if not isinstance(port, int) or port < 1 or port > 65535:
            errors.append("Port must be an integer between 1 and 65535.")
        shared = config.get("shared_folders")
        if not isinstance(shared, list) or len(shared) == 0:
            errors.append("At least one shared folder is required.")
        else:
            for i, entry in enumerate(shared, start=1):
                if not isinstance(entry, dict):
                    errors.append(f"Shared folder #{i} is invalid.")
                    continue
                name = str(entry.get("name", "")).strip()
                path = str(entry.get("path", "")).strip()
                if not name:
                    errors.append(f"Shared folder #{i} is missing a name.")
                if not path:
                    errors.append(f"Shared folder #{i} is missing a path.")
        host = config.get("host")
        if not isinstance(host, str) or not host.strip():
            errors.append("Host must be a non-empty string.")
        return errors

    def save_config(self) -> bool:
        try:
            config = self._ui_to_config()
        except Exception as e:
            messagebox.showerror("Invalid config", f"Could not read config from UI:\n{e}")
            return False
        errors = self._validate_config(config)
        if errors:
            messagebox.showerror("Invalid config", "\n".join(errors))
            return False
        try:
            save_config_file(self.config_path, config)
            self.config = config
            self._log(f"Saved config to {self.config_path}")
            return True
        except Exception as e:
            messagebox.showerror("Save error", f"Could not save config:\n{e}")
            self._log(f"ERROR saving config: {e}")
            return False

    # ---------- Folder actions ----------

    def add_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select folder to share")
        if not folder:
            return
        folder_path = str(Path(folder))
        default_name = Path(folder_path).name or folder_path
        name = simpledialog.askstring("Folder name", "Display name for this folder:", initialvalue=default_name, parent=self.root)
        if name is None:
            return
        name = name.strip() or default_name
        self.shared_folders.append({"name": name, "path": folder_path})
        self._refresh_folders_tree()
        # Select the newly added row.
        new_iid = str(len(self.shared_folders) - 1)
        if self.folders_tree.exists(new_iid):
            self.folders_tree.selection_set(new_iid)
            self.folders_tree.see(new_iid)
        self._log(f"Added shared folder: {name} -> {folder_path}")

    def remove_selected_folder(self) -> None:
        sel = self.folders_tree.selection()
        if not sel:
            messagebox.showinfo("Remove folder", "Select a folder to remove.")
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.shared_folders):
            removed = self.shared_folders.pop(idx)
            self._refresh_folders_tree()
            self._log(f"Removed shared folder: {removed.get('name', '')} -> {removed.get('path', '')}")

    # ---------- Server control ----------

    def _is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start_server(self) -> None:
        if self._is_running():
            messagebox.showinfo("Server", "Server is already running.")
            return
        if not self.server_py.exists():
            messagebox.showerror("Start error", f"server.py not found at:\n{self.server_py}")
            return
        # Save/validate before starting.
        if not self.save_config():
            return
        port = int(self.config.get("port", DEFAULT_CONFIG["port"]))
        python_cmd = "python" if getattr(sys, "frozen", False) else sys.executable
        cmd = [python_cmd, str(self.server_py), "--config", str(self.config_path)]
        self._log(f"Starting server: {' '.join(cmd)}")
        try:
            creationflags = 0
            if os.name == "nt":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.process = subprocess.Popen(
                cmd,
                cwd=str(self.server_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                creationflags=creationflags,
            )
        except Exception as e:
            self.process = None
            messagebox.showerror("Start error", f"Could not start server:\n{e}")
            self._log(f"ERROR starting server: {e}")
            self._set_status("Stopped")
            return

        self._set_status("Running")
        self.start_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self._log(f"Server process started (pid {self.process.pid}) on port {port}.")
        self._start_reader_thread()

    def _start_reader_thread(self) -> None:
        proc = self.process
        if proc is None:
            return

        def reader() -> None:
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    self.log_queue.put(line.rstrip("\n"))
            except Exception as e:
                self.log_queue.put(f"[gui] Log reader error: {e}")
            finally:
                try:
                    code = proc.wait(timeout=5)
                except Exception:
                    code = proc.poll()
                self.log_queue.put(f"__LIVEPLAY_EXIT__:{code}")

        t = threading.Thread(target=reader, name="liveplay-server-log-reader", daemon=True)
        self.reader_thread = t
        t.start()

    def stop_server(self) -> None:
        proc = self.process
        if proc is None or proc.poll() is not None:
            self._log("Server is not running.")
            self._set_status("Stopped")
            return
        self._log("Stopping server...")
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._log("Server did not exit after terminate; killing...")
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    pass
        except Exception as e:
            self._log(f"ERROR stopping server: {e}")

    # ---------- Log / status ----------

    def _log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _poll_log_queue(self) -> None:
        try:
            while True:
                item = self.log_queue.get_nowait()
                if item.startswith("__LIVEPLAY_EXIT__:"):
                    code_str = item.split(":", 1)[1]
                    self._log(f"Server exited with code {code_str}.")
                    # Clear process reference if it is the same process.
                    if self.process is not None and self.process.poll() is not None:
                        self.process = None
                    self._set_status("Stopped")
                    self.start_btn.config(state="normal")
                    self.stop_btn.config(state="disabled")
                else:
                    self._log(item)
        except queue.Empty:
            pass
        # Also detect unexpected death (e.g. if reader missed it).
        if self.process is not None and self.process.poll() is not None:
            # Reader thread will report exit; avoid double-handling.
            pass
        self.root.after(100, self._poll_log_queue)

    def _set_status(self, status: str) -> None:
        self.status_var.set(status)
        if status.lower() == "running":
            self.status_label.configure(foreground="#0a7a0a")
        else:
            self.status_label.configure(foreground="#a03030")

    def _refresh_urls(self) -> None:
        port_text = self.port_var.get().strip()
        try:
            port = int(port_text)
            if port < 1 or port > 65535:
                raise ValueError
            port_display = str(port)
        except Exception:
            port_display = "<invalid-port>"

        self.hotspot_url_var.set(f"http://192.168.137.1:{port_display}")
        ips = detect_local_ips()
        if port_display == "<invalid-port>":
            self.detected_url_var.set("(fix port to show URLs)")
        elif ips:
            self.detected_url_var.set("  ".join(f"http://{ip}:{port_display}" for ip in ips))
        else:
            self.detected_url_var.set("(no non-loopback IPv4 detected)")

    # ---------- Close ----------

    def on_close(self) -> None:
        if self._is_running():
            if not messagebox.askyesno("Quit", "Server is running. Stop it and quit?"):
                return
            self.stop_server()
            # Give it a moment to exit.
            proc = self.process
            if proc is not None:
                try:
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    # Use ttk theme if available for a cleaner look.
    try:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "clam" in style.theme_names():
            style.theme_use("clam")
    except Exception:
        pass
    LiveplayGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
