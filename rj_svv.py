#!/usr/bin/env python3
"""
Termux Multi-Tab Roblox Private Server (SVV) Joiner & Auto-Rejoin Tool.
Runs on Android Termux using Python 3 standard library only.
Supports Root (su), Shizuku (rish), or direct am/pm execution.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from typing import Any


APP_NAME = "NEYMON AUTO SVV"
VERSION = "1.0.0"

BANNER_WIDE = (
    r" _   _ _______   ____  __  ___  _   _      _   _   _ _____ ___     ______     ____     __",
    r"| \ | | ____\ \ / /  \/  |/ _ \| \ | |    / \ | | | |_   _/ _ \   / ___\ \   / /\ \   / /",
    r"|  \| |  _|  \ V /| |\/| | | | |  \| |   / _ \| | | | | || | | |  \___ \\ \ / /  \ \ / / ",
    r"| |\  | |___  | | | |  | | |_| | |\  |  / ___ \ |_| | | || |_| |   ___) |\ V /    \ V /  ",
    r"|_| \_|_____| |_| |_|  |_|\___/|_| \_| /_/   \_\___/  |_| \___/   |____/  \_/      \_/   ",
)

BANNER_STACKED = (
    r" _   _ _______   ____  __  ___  _   _ ",
    r"| \ | | ____\ \ / /  \/  |/ _ \| \ | |",
    r"|  \| |  _|  \ V /| |\/| | | | |  \| |",
    r"| |\  | |___  | | | |  | | |_| | |\  |",
    r"|_| \_|_____| |_| |_|  |_|\___/|_| \_|",
    r"    _   _   _ _____ ___    ______     ____     __",
    r"   / \ | | | |_   _/ _ \  / ___\ \   / /\ \   / /",
    r"  / _ \| | | | | || | | | \___ \\ \ / /  \ \ / / ",
    r" / ___ \ |_| | | || |_| |  ___) |\ V /    \ V /  ",
    r"/_/   \_\___/  |_| \___/  |____/  \_/      \_/   ",
)
DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

PRESENCE_API_URL = "https://presence.roblox.com/v1/presence/users"
USERS_AUTH_URL = "https://users.roblox.com/v1/users/authenticated"
WEBKIT_EPOCH_OFFSET = 11644473600
GOFILE_API_BASE = "https://api.gofile.io"
GOFILE_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
GOFILE_WT_SALT = "12af056dacea0b"

DEFAULT_CONFIG: dict[str, Any] = {
    "exec_mode": "auto",  # auto | root | shizuku | direct
    "svv_link": "",
    "uri_mode": "roblox_uri",  # roblox_uri | https_uri
    "package_keywords": [
        "roblox",
        "rblx",
        "rbx",
        "vng",
        "delta",
        "codex",
        "arceus",
        "fluxus",
        "hydrogen",
        "krnl",
        "vegax",
        "zam",
        "delt",
    ],
    "launch_delay_sec": 5.0,
    "force_stop_before_join": True,
    "post_stop_delay_sec": 1.5,
    "watchdog": {
        "check_interval_sec": 8.0,
        "startup_grace_sec": 60.0,
        "rejoin_interval_sec": 0.0,  # 0 = disabled; >0 = periodic rejoin
        "check_presence_api": True,
        "check_app_logs": True,
        "presence_offline_strikes": 4,
    },
    "tabs": [],
}


class Colors:
    """ANSI colors for Termux terminal output."""

    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"

    @classmethod
    def enabled(cls) -> bool:
        return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

    @classmethod
    def fmt(cls, text: str, *codes: str) -> str:
        if not cls.enabled() or not codes:
            return text
        return "".join(codes) + text + cls.RESET


@dataclass(frozen=True)
class ParsedSVV:
    """Normalized private server link representations."""

    raw: str
    kind: str
    roblox_uri: str
    https_uri: str
    place_id: str | None = None
    link_code: str | None = None
    share_code: str | None = None

    def get_uri(self, uri_mode: str) -> str:
        if uri_mode == "raw_link":
            return self.raw
        if uri_mode == "https_uri" and self.https_uri:
            return self.https_uri
        return self.roblox_uri


def log(msg: str, level: str = "INFO") -> None:
    """Print timestamped status line."""
    now = datetime.now().strftime("%H:%M:%S")
    color_map = {
        "INFO": Colors.CYAN,
        "OK": Colors.GREEN,
        "WARN": Colors.YELLOW,
        "ERR": Colors.RED,
    }
    tag = Colors.fmt(f"[{level}]", Colors.BOLD, color_map.get(level, Colors.WHITE))
    print(f"{Colors.fmt(now, Colors.DIM)} {tag} {msg}")


def natural_sort_key(text: str) -> list[Any]:
    """Sort strings with embedded numbers naturally (e.g. client2 before client10)."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


def deep_merge_defaults(loaded: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Recursively fill missing keys from defaults without overwriting user values."""
    merged = copy.deepcopy(defaults)
    for key, value in loaded.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_defaults(value, merged[key])
        else:
            merged[key] = value
    return merged


def load_config(path: str = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load JSON config or create a fresh default config file."""
    if not os.path.exists(path):
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        save_config(cfg, path)
        return cfg
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid config format in {path}: expected JSON object")
    old_wd = data.get("watchdog") if isinstance(data.get("watchdog"), dict) else {}
    migrated = False
    if "check_app_logs" not in old_wd:
        # Upgrade v1 watchdog defaults (which had presence disabled and 15s interval)
        old_wd["check_presence_api"] = True
        old_wd["check_app_logs"] = True
        if old_wd.get("check_interval_sec") == 15.0:
            old_wd["check_interval_sec"] = 8.0
        data["watchdog"] = old_wd
        migrated = True
    cfg = deep_merge_defaults(data, DEFAULT_CONFIG)
    if migrated:
        save_config(cfg, path)
    return cfg


def save_config(cfg: dict[str, Any], path: str = DEFAULT_CONFIG_PATH) -> None:
    """Persist config atomically to disk."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp_path, path)


def resolve_redirect_url(url: str, timeout: float = 8.0) -> str:
    """Follow HTTP redirects for shortened Roblox links (e.g. ro.blox.com) without fetching full body."""
    class _NoRobloxRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if newurl.lower().startswith("roblox://"):
                raise urllib.error.HTTPError(newurl, code, msg, headers, fp)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(_NoRobloxRedirect())
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36"},
        method="HEAD",
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.geturl()
    except urllib.error.HTTPError as exc:
        if exc.url and exc.url.lower().startswith("roblox://"):
            return exc.url
        loc = exc.headers.get("Location") if exc.headers else None
        if loc:
            return loc
        raise


def parse_svv_link(raw_input: str, follow_redirects: bool = False) -> ParsedSVV:
    """
    Parse a Roblox private server (SVV) link into deep-link and HTTPS URIs.

    Supported formats:
    1. Share link: https://www.roblox.com/share?code=<code>&type=Server
    2. Legacy VIP link: https://www.roblox.com/games/<placeId>?privateServerLinkCode=<code>
    3. Games start link: https://www.roblox.com/games/start?placeId=<id>&linkCode=<code>
    4. AppsFlyer/ro.blox.com wrapper containing af_dp / af_web_dp (or HTTP redirect)
    5. Direct deep link: roblox://...
    6. Shorthand: <placeId>:<linkCode>
    """
    raw = raw_input.strip()
    if not raw:
        raise ValueError("SVV link cannot be empty.")

    if raw.lower().startswith("roblox://"):
        return ParsedSVV(
            raw=raw,
            kind="direct_roblox_uri",
            roblox_uri=raw,
            https_uri="",
        )

    shorthand_match = re.fullmatch(r"(\d+)\s*[:|]\s*([A-Za-z0-9_-]+)", raw)
    if shorthand_match:
        place_id, link_code = shorthand_match.groups()
        return ParsedSVV(
            raw=raw,
            kind="shorthand",
            roblox_uri=f"roblox://placeId={place_id}&linkCode={link_code}",
            https_uri=f"https://www.roblox.com/games/{place_id}?privateServerLinkCode={link_code}",
            place_id=place_id,
            link_code=link_code,
        )

    candidate = raw if "://" in raw else f"https://{raw}"
    parsed = urllib.parse.urlparse(candidate)
    query = urllib.parse.parse_qs(parsed.query)

    # Case 0: ro.blox.com / AppsFlyer deep link wrapper (af_dp / af_web_dp)
    af_dp = _first_query(query, "af_dp")
    if af_dp and af_dp.lower().startswith("roblox://"):
        af_web_dp = _first_query(query, "af_web_dp") or ""
        return ParsedSVV(
            raw=raw,
            kind="ro_blox_wrapper",
            roblox_uri=af_dp,
            https_uri=af_web_dp,
        )
    af_web_dp = _first_query(query, "af_web_dp")
    if af_web_dp and af_web_dp != raw:
        return parse_svv_link(af_web_dp, follow_redirects=False)

    # Case 1: Modern share link (/share?code=...&type=Server or /share-links?code=...)
    share_code = _first_query(query, "code")
    if share_code and ("share" in parsed.path.lower() or "type" in query):
        share_type = _first_query(query, "type") or "Server"
        encoded_code = urllib.parse.quote(share_code, safe="")
        encoded_type = urllib.parse.quote(share_type, safe="")
        return ParsedSVV(
            raw=raw,
            kind="share_link",
            roblox_uri=f"roblox://navigation/share_links?code={encoded_code}&type={encoded_type}",
            https_uri=f"https://www.roblox.com/share?code={encoded_code}&type={encoded_type}",
            share_code=share_code,
        )

    # Case 2: Legacy privateServerLinkCode / linkCode
    link_code = _first_query(query, "privateServerLinkCode") or _first_query(query, "linkCode")
    place_match = re.search(r"/games/(\d+)", parsed.path)
    place_id = place_match.group(1) if place_match else _first_query(query, "placeId")

    if place_id and link_code:
        encoded_code = urllib.parse.quote(link_code, safe="")
        return ParsedSVV(
            raw=raw,
            kind="legacy_vip_link",
            roblox_uri=f"roblox://placeId={place_id}&linkCode={encoded_code}",
            https_uri=f"https://www.roblox.com/games/{place_id}?privateServerLinkCode={encoded_code}",
            place_id=place_id,
            link_code=link_code,
        )

    # Case 3: Shortened link needing HTTP redirect resolution (e.g. ro.blox.com/Ebh5, rblx.co)
    if follow_redirects and parsed.scheme in ("http", "https"):
        try:
            resolved = resolve_redirect_url(candidate)
            if resolved and resolved != candidate:
                return parse_svv_link(resolved, follow_redirects=False)
        except (urllib.error.URLError, TimeoutError, ValueError):
            pass

    # Case 4: Place ID only (no private server code)
    if place_id and not link_code:
        return ParsedSVV(
            raw=raw,
            kind="place_only",
            roblox_uri=f"roblox://placeId={place_id}",
            https_uri=f"https://www.roblox.com/games/{place_id}",
            place_id=place_id,
        )

    raise ValueError(
        "Unrecognized SVV link format. Supported: "
        "https://www.roblox.com/share?code=...&type=Server, "
        "https://www.roblox.com/games/<placeId>?privateServerLinkCode=..., "
        "https://ro.blox.com/..., roblox://..., or <placeId>:<linkCode>"
    )


def _first_query(query: dict[str, list[str]], key: str) -> str | None:
    for k, vals in query.items():
        if k.lower() == key.lower() and vals:
            return vals[0].strip()
    return None


def restore_tty() -> None:
    """Restore standard TTY input/output/echo flags in case Android su altered the PTY."""
    if os.name == "nt":
        return
    try:
        import termios  # noqa: PLC0415

        for stream in (sys.stdin, sys.stdout):
            if stream.isatty():
                fd = stream.fileno()
                attrs = termios.tcgetattr(fd)
                attrs[0] |= termios.ICRNL
                attrs[1] |= termios.OPOST | termios.ONLCR
                attrs[3] |= termios.ICANON | termios.ECHO | termios.ECHOE | termios.ECHOK | termios.ISIG
                attrs[6][termios.VMIN] = 1
                attrs[6][termios.VTIME] = 0
                termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except Exception:
        pass


class AndroidExecutor:
    """Executes Android shell commands via root (su), Shizuku (rish), or direct shell."""

    def __init__(self, mode: str = "auto") -> None:
        self.requested_mode = mode
        self.resolved_mode = self._resolve_mode(mode)

    @staticmethod
    def _subprocess_kwargs(timeout: float) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "capture_output": True,
            "text": True,
            "timeout": timeout,
            "check": False,
        }
        if os.name != "nt":
            kwargs["start_new_session"] = True
        return kwargs

    @classmethod
    def _can_run(cls, cmd: list[str], timeout: float = 4.0) -> bool:
        try:
            proc = subprocess.run(cmd, **cls._subprocess_kwargs(timeout))
            restore_tty()
            return proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            restore_tty()
            return False

    def _resolve_mode(self, mode: str) -> str:
        if mode in ("root", "shizuku", "direct"):
            return mode
        if shutil.which("su") and self._can_run(["su", "-c", "id -u"]):
            proc = subprocess.run(["su", "-c", "id -u"], **self._subprocess_kwargs(4.0))
            restore_tty()
            if proc.stdout.strip() == "0":
                return "root"
        if shutil.which("rish") and self._can_run(["rish", "-c", "id"]):
            return "shizuku"
        return "direct"

    def build_shell_argv(self, shell_cmd: str) -> list[str]:
        if self.resolved_mode == "root":
            return ["su", "-c", shell_cmd]
        if self.resolved_mode == "shizuku":
            return ["rish", "-c", shell_cmd]
        return ["sh", "-c", shell_cmd]

    def run(self, shell_cmd: str, timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
        argv = self.build_shell_argv(shell_cmd)
        try:
            proc = subprocess.run(argv, **self._subprocess_kwargs(timeout))
        except (OSError, subprocess.SubprocessError) as exc:
            proc = subprocess.CompletedProcess(argv, 124, "", str(exc))
        restore_tty()
        return proc

    def list_packages(self, keywords: list[str], third_party_only: bool = False) -> list[str]:
        """List installed Android packages matching any keyword (case-insensitive)."""
        flag = " -3" if third_party_only else ""
        cmd = (
            'PATH="$PATH:/system/bin:/system/xbin"; '
            f"(pm list packages{flag} 2>/dev/null || cmd package list packages{flag})"
        )
        proc = self.run(cmd)
        if proc.returncode != 0:
            err = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
            raise RuntimeError(f"pm list packages failed ({self.resolved_mode}): {err}")

        lowered_kw = [k.lower().strip() for k in keywords if k.strip()]
        packages: list[str] = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line.startswith("package:"):
                continue
            pkg = line[len("package:") :].strip()
            if not lowered_kw or any(kw in pkg.lower() for kw in lowered_kw):
                packages.append(pkg)
        return sorted(set(packages), key=natural_sort_key)

    def query_roblox_scheme_packages(self) -> list[str]:
        """Find all installed packages (including App Cloner random IDs) handling roblox://."""
        cmd = (
            'PATH="$PATH:/system/bin:/system/xbin"; '
            "(cmd package query-activities --brief -a android.intent.action.VIEW "
            "-d 'roblox://navigation/share_links' 2>/dev/null "
            "|| pm query-activities --brief -a android.intent.action.VIEW "
            "-d 'roblox://navigation/share_links' 2>/dev/null "
            "|| cmd package query-activities -a android.intent.action.VIEW "
            "-d 'roblox://navigation/share_links')"
        )
        proc = self.run(cmd)
        if proc.returncode != 0:
            return []

        found: list[str] = []
        for line in proc.stdout.splitlines():
            s = line.strip()
            comp_match = re.search(r"([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/[A-Za-z0-9_.$/]+", s)
            if comp_match:
                found.append(comp_match.group(1))
                continue
            pkg_match = re.search(r"packageName=([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)", s)
            if pkg_match:
                found.append(pkg_match.group(1))
        return sorted(set(found), key=natural_sort_key)

    def get_clone_label(self, package: str) -> str:
        """Read App Cloner display name (e.g. DeltaVNGCloneVIP(ZM) 01) if present."""
        cmd = f'PATH="$PATH:/system/bin:/system/xbin"; dumpsys package {shlex.quote(package)}'
        proc = self.run(cmd, timeout=8.0)
        if proc.returncode != 0 or not proc.stdout:
            return ""
        match = re.search(
            r"com\.applisto\.appcloner\.name\s*[=:]\s*([^\n}]+?)(?:,\s*(?:[a-zA-Z0-9_]+\.)|\s*}|\s*$)",
            proc.stdout,
        )
        if match:
            return match.group(1).strip()
        return ""

    def discover_roblox_tabs(self, keywords: list[str]) -> list[tuple[str, str]]:
        """
        Discover installed Roblox & cloned APK packages + labels.
        Combines roblox:// intent query (catches random App Cloner packages like vip.hfyphqvv)
        with keyword package filtering.
        """
        pkgs = set(self.query_roblox_scheme_packages())
        try:
            pkgs.update(self.list_packages(keywords))
        except RuntimeError:
            if not pkgs:
                raise

        tabs: list[tuple[str, str]] = []
        for pkg in sorted(pkgs, key=natural_sort_key):
            label = self.get_clone_label(pkg)
            tabs.append((pkg, label))
        tabs.sort(key=lambda item: natural_sort_key(item[1] or item[0]))
        return tabs

    def is_package_running(self, package: str) -> bool:
        """Return True if the package currently has a live process."""
        q_pkg = shlex.quote(package)
        cmd = (
            'PATH="$PATH:/system/bin:/system/xbin"; '
            f"pidof {q_pkg} 2>/dev/null; "
            "(ps -A -o NAME= 2>/dev/null || ps -A 2>/dev/null || ps 2>/dev/null)"
        )
        proc = self.run(cmd, timeout=10.0)
        if proc.returncode == 124:
            # Transient timeout running su/ps — do not falsely kill a healthy tab
            return True
        out = proc.stdout or ""
        if not out.strip() and proc.returncode != 0:
            return True
        for line in out.splitlines():
            for tok in line.split():
                if tok == package or tok.startswith(package + ":"):
                    return True
        return False

    def check_tab_disconnect_log(self, package: str, min_mtime_unix: float) -> str | None:
        """Inspect latest Roblox engine log file for disconnect errors newer than min_mtime_unix (Root)."""
        if self.resolved_mode != "root":
            return None
        q_pkg = shlex.quote(package)
        cmd = (
            f"for d in /data/user/0/{q_pkg}/files/appData/logs /data/data/{q_pkg}/files/appData/logs "
            f"/data/user/0/{q_pkg}/files/logs /data/data/{q_pkg}/files/logs "
            f"/sdcard/Android/data/{q_pkg}/files/logs; do "
            '[ -d "$d" ] && ls -1t "$d" 2>/dev/null | while IFS= read -r f; do '
            '[ -f "$d/$f" ] && echo "$d/$f"; break; done; done | head -n 1'
        )
        path_proc = self.run(cmd)
        if path_proc.returncode != 0:
            return None
        log_path = path_proc.stdout.strip().splitlines()[0].strip() if path_proc.stdout.strip() else ""
        if not log_path:
            return None

        q_log = shlex.quote(log_path)
        meta_proc = self.run(f"stat -c '%Y' {q_log} 2>/dev/null")
        if meta_proc.returncode == 0 and meta_proc.stdout.strip().isdigit():
            if int(meta_proc.stdout.strip()) <= int(min_mtime_unix):
                return None

        tail_proc = self.run(f"tail -n 80 {q_log} 2>/dev/null")
        if tail_proc.returncode != 0 or not tail_proc.stdout:
            return None
        return detect_disconnect_in_log_text(tail_proc.stdout)

    def force_stop(self, package: str) -> tuple[bool, str]:
        proc = self.run(f"am force-stop {shlex.quote(package)}")
        if proc.returncode != 0:
            return False, (proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}")
        return True, ""

    def launch_uri(self, package: str, uri: str) -> tuple[bool, str]:
        q_uri = shlex.quote(uri)
        q_pkg = shlex.quote(package)
        cmd = f"am start -a android.intent.action.VIEW -d {q_uri} -p {q_pkg}"
        proc = self.run(cmd)
        output = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0 and "Error:" not in output:
            return True, output

        # Fallback for clones requiring explicit ActivityProtocolLaunch component
        comp = shlex.quote(f"{package}/com.roblox.client.ActivityProtocolLaunch")
        retry = self.run(f"am start -a android.intent.action.VIEW -d {q_uri} -n {comp}")
        retry_out = (retry.stdout + "\n" + retry.stderr).strip()
        if retry.returncode == 0 and "Error:" not in retry_out:
            return True, retry_out
        return False, retry_out or output or f"exit {retry.returncode}"

    def _find_data_dir(self, package: str) -> str | None:
        q_pkg = shlex.quote(package)
        cmd = (
            f"for d in /data/user/0/{q_pkg} /data/data/{q_pkg}; do "
            'if [ -d "$d" ]; then echo "$d"; break; fi; done'
        )
        proc = self.run(cmd)
        if proc.returncode == 0:
            lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
            if lines:
                return lines[0]
        return None

    def _find_cookie_db_path(self, package: str) -> str | None:
        q_pkg = shlex.quote(package)
        cmd = (
            f"for p in /data/user/0/{q_pkg}/app_webview/Default/Cookies "
            f"/data/data/{q_pkg}/app_webview/Default/Cookies; do "
            'if [ -f "$p" ]; then echo "$p"; break; fi; done'
        )
        proc = self.run(cmd)
        if proc.returncode == 0:
            path = proc.stdout.strip().splitlines()
            if path and path[0].strip():
                return path[0].strip()
        return None

    def read_logged_cookie(self, package: str) -> str:
        """Read current .ROBLOSECURITY cookie from NativeCookieStorage or WebView DB+WAL (Root)."""
        if self.resolved_mode != "root":
            return ""
        data_dir = self._find_data_dir(package)
        if data_dir:
            prefs_path = f"{data_dir}/shared_prefs/WebViewCookieHandlerNativeStorage.xml"
            proc = self.run(f"cat {shlex.quote(prefs_path)} 2>/dev/null")
            if proc.returncode == 0 and proc.stdout.strip():
                ck = read_cookie_from_native_xml(proc.stdout)
                if ck:
                    return ck

        db_path = self._find_cookie_db_path(package)
        if db_path:
            with tempfile.TemporaryDirectory(prefix="rbx_read_") as tmp_dir:
                tmp_db = os.path.join(tmp_dir, "Cookies")
                q_db = shlex.quote(db_path)
                q_dir = shlex.quote(tmp_dir)
                cp_out = self.run(
                    f"cp {q_db} {q_dir}/Cookies && "
                    f"(cp {q_db}-wal {q_dir}/Cookies-wal 2>/dev/null || true) && "
                    f"(cp {q_db}-shm {q_dir}/Cookies-shm 2>/dev/null || true) && "
                    f"chmod 666 {q_dir}/*"
                )
                if cp_out.returncode == 0:
                    ck = read_cookie_from_sqlite(tmp_db)
                    if ck:
                        return ck
        return ""

    def read_app_storage_user(self, package: str) -> tuple[int | None, str]:
        """Fallback: read cached UserId/Username from Roblox appStorage.json if present (Root)."""
        if self.resolved_mode != "root":
            return None, ""
        data_dir = self._find_data_dir(package)
        if not data_dir:
            return None, ""
        q_files = shlex.quote(f"{data_dir}/files")
        cmd = (
            f"for f in {q_files}/appData/LocalStorage/appStorage.json "
            f"{q_files}/AppStorage.json; do "
            'if [ -f "$f" ]; then cat "$f"; break; fi; done'
        )
        proc = self.run(cmd)
        if proc.returncode != 0 or not proc.stdout.strip():
            return None, ""
        return parse_app_storage_user(proc.stdout)

    def inject_roblox_cookie(self, package: str, cookie: str) -> tuple[bool, str]:
        """
        Inject .ROBLOSECURITY cookie into both Roblox NativeCookieStorage SharedPreferences
        (WebViewCookieHandlerNativeStorage.xml) and Android WebView Cookies SQLite DB (Root).
        """
        if self.resolved_mode != "root":
            return False, "Cần quyền Root (su) để ghi cookie vào /data/data/<package>."

        self.force_stop(package)
        data_dir = self._find_data_dir(package)
        if not data_dir:
            q_pkg = shlex.quote(package)
            self.run(f"monkey -p {q_pkg} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1")
            time.sleep(5.0)
            self.force_stop(package)
            data_dir = self._find_data_dir(package)
            if not data_dir:
                return False, f"Không tìm thấy thư mục dữ liệu của {package}."

        uid_proc = self.run(f"stat -c '%u' {shlex.quote(data_dir)}")
        uid = uid_proc.stdout.strip() if uid_proc.returncode == 0 else ""
        uid_gid = f"{uid}:{uid}" if uid.isdigit() else ""

        # 1. Write WebViewCookieHandlerNativeStorage.xml (used by Roblox VersionB / 2.748+)
        prefs_dir = f"{data_dir}/shared_prefs"
        prefs_xml_path = f"{prefs_dir}/WebViewCookieHandlerNativeStorage.xml"
        existing_xml_proc = self.run(f"cat {shlex.quote(prefs_xml_path)} 2>/dev/null")
        existing_xml = existing_xml_proc.stdout if existing_xml_proc.returncode == 0 else ""
        new_xml = build_native_cookie_prefs_xml(existing_xml, cookie)

        tmp_xml_fd, tmp_xml_path = tempfile.mkstemp(prefix="rbx_prefs_", suffix=".xml")
        try:
            with os.fdopen(tmp_xml_fd, "w", encoding="utf-8") as xf:
                xf.write(new_xml)
            os.chmod(tmp_xml_path, 0o644)
            q_pdir = shlex.quote(prefs_dir)
            q_pxml = shlex.quote(prefs_xml_path)
            q_txml = shlex.quote(tmp_xml_path)
            chown_dir = f"chown {uid_gid} {q_pdir} && " if uid_gid else ""
            chown_file = f"chown {uid_gid} {q_pxml} && " if uid_gid else ""
            pref_cmd = (
                f"mkdir -p {q_pdir} && {chown_dir}chmod 771 {q_pdir} && "
                f"cp {q_txml} {q_pxml} && {chown_file}chmod 660 {q_pxml} && "
                f"(restorecon -R {q_pdir} 2>/dev/null || true)"
            )
            pr = self.run(pref_cmd)
            if pr.returncode != 0:
                return False, f"Ghi NativeCookieStorage lỗi: {pr.stderr.strip() or pr.stdout.strip()}"
        finally:
            try:
                os.remove(tmp_xml_path)
            except OSError:
                pass

        # 2. Also update WebView SQLite Cookies DB if present (covers older builds + WebView cache)
        db_path = self._find_cookie_db_path(package)
        if db_path:
            q_db = shlex.quote(db_path)
            db_owner_proc = self.run(f"stat -c '%u:%g' {q_db}")
            db_owner = db_owner_proc.stdout.strip() if db_owner_proc.returncode == 0 else uid_gid
            tmp_fd, tmp_path = tempfile.mkstemp(prefix="rbx_cookies_", suffix=".db")
            os.close(tmp_fd)
            q_tmp = shlex.quote(tmp_path)
            try:
                cp_out = self.run(f"cp {q_db} {q_tmp} && chmod 666 {q_tmp}")
                if cp_out.returncode == 0:
                    inject_cookie_into_sqlite(tmp_path, cookie)
                    chown_db = f"chown {shlex.quote(db_owner)} {q_db} && " if db_owner and ":" in db_owner else ""
                    restore_cmd = (
                        f"rm -f {q_db}-wal {q_db}-shm {q_db}-journal && "
                        f"cp {q_tmp} {q_db} && "
                        f"{chown_db}"
                        f"chmod 600 {q_db} && "
                        f"(restorecon {q_db} 2>/dev/null || true)"
                    )
                    self.run(restore_cmd)
            finally:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        return True, prefs_xml_path

    def install_apk(self, apk_path: str) -> tuple[bool, str]:
        """Install an APK via pm install -r (requires Root or Shizuku)."""
        if self.resolved_mode not in ("root", "shizuku"):
            return False, "Cần quyền Root (su) hoặc Shizuku (rish) để tự cài APK."
        cmd = (
            'PATH="$PATH:/system/bin:/system/xbin"; '
            f"pm install -r {shlex.quote(apk_path)}"
        )
        proc = self.run(cmd, timeout=180.0)
        out = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0 and "Success" in out:
            return True, out
        return False, out or f"exit {proc.returncode}"

    def uninstall_package(self, package: str) -> tuple[bool, str]:
        """Uninstall an installed app/clone package via pm uninstall (Root or Shizuku)."""
        if self.resolved_mode not in ("root", "shizuku"):
            return False, "Cần quyền Root (su) hoặc Shizuku (rish) để gỡ tab clone."
        self.force_stop(package)
        q_pkg = shlex.quote(package)
        cmd = (
            'PATH="$PATH:/system/bin:/system/xbin"; '
            f"(pm uninstall {q_pkg} 2>/dev/null || cmd package uninstall {q_pkg})"
        )
        proc = self.run(cmd, timeout=60.0)
        out = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0 and "Success" in out:
            return True, out
        return False, out or f"exit {proc.returncode}"


def normalize_cookie(raw: str) -> str:
    """Normalize pasted .ROBLOSECURITY cookie value."""
    val = raw.strip().strip("\"'")
    if val.lower().startswith("cookie:"):
        val = val[7:].strip()
    if ";" in val:
        parts = [p.strip() for p in val.split(";") if p.strip()]
        matched = next((p for p in parts if p.startswith(".ROBLOSECURITY=")), None)
        val = matched if matched is not None else parts[0]
    if val.startswith(".ROBLOSECURITY="):
        val = val[len(".ROBLOSECURITY=") :].strip()
    return val


def verify_roblox_cookie(cookie: str, timeout: float = 10.0) -> tuple[int, str, str]:
    """Validate .ROBLOSECURITY cookie against Roblox users API. Returns (user_id, username, display_name)."""
    clean = normalize_cookie(cookie)
    if not clean:
        raise ValueError("Cookie rỗng.")
    req = urllib.request.Request(
        USERS_AUTH_URL,
        headers={
            "Cookie": f".ROBLOSECURITY={clean}",
            "Accept": "application/json",
            "User-Agent": "TermuxRobloxSVVTool/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError("Cookie die hoặc đã hết hạn (HTTP 401/403).") from exc
        raise ValueError(f"Lỗi kiểm tra cookie (HTTP {exc.code}).") from exc
    uid = data.get("id")
    name = data.get("name") or ""
    display = data.get("displayName") or name
    if not uid or not name:
        raise ValueError("Cookie không hợp lệ (không lấy được thông tin acc).")
    return int(uid), str(name), str(display)


COOKIE_DOMAINS = (".roblox.com", ".robloxapp.vnggames.com")


def build_native_cookie_prefs_xml(existing_xml: str, cookie: str, now_ms: int | None = None) -> str:
    """Build or update WebViewCookieHandlerNativeStorage.xml with .ROBLOSECURITY."""
    clean = normalize_cookie(cookie)
    if not clean:
        raise ValueError("Cookie rỗng.")
    ts_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)

    root: ET.Element
    if existing_xml.strip():
        try:
            root = ET.fromstring(existing_xml)
            if root.tag != "map":
                root = ET.Element("map")
        except ET.ParseError:
            root = ET.Element("map")
    else:
        root = ET.Element("map")

    managed_keys = {
        ".ROBLOSECURITY",
        ".ROBLOSECURITY__write_time",
        ".ROBLOSECURITY__write_source",
        ".ROBLOSECURITY__delete_time",
        ".ROBLOSECURITY__delete_source",
        "__migrated_from_webview_v5__",
    }
    for child in list(root):
        if child.attrib.get("name") in managed_keys:
            root.remove(child)

    el_cookie = ET.SubElement(root, "string", {"name": ".ROBLOSECURITY"})
    el_cookie.text = clean
    ET.SubElement(root, "long", {"name": ".ROBLOSECURITY__write_time", "value": str(ts_ms)})
    el_src = ET.SubElement(root, "string", {"name": ".ROBLOSECURITY__write_source"})
    el_src.text = "MIGRATION"
    ET.SubElement(root, "boolean", {"name": "__migrated_from_webview_v5__", "value": "true"})

    ET.indent(root, space="    ")
    return "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n" + ET.tostring(
        root, encoding="unicode"
    ) + "\n"


def read_cookie_from_native_xml(xml_text: str) -> str:
    """Extract .ROBLOSECURITY value from WebViewCookieHandlerNativeStorage.xml if present."""
    if not xml_text.strip():
        return ""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return ""
    for child in root:
        if child.tag == "string" and child.attrib.get("name") == ".ROBLOSECURITY":
            return (child.text or "").strip()
    return ""


def parse_app_storage_user(raw_json: str) -> tuple[int | None, str]:
    """Extract (user_id, username) from Roblox appStorage.json text if present."""
    try:
        data = json.loads(raw_json)
    except ValueError:
        return None, ""
    if not isinstance(data, dict):
        return None, ""
    raw_uid = data.get("UserId") or data.get("userId")
    uid = int(raw_uid) if str(raw_uid or "").isdigit() else None
    uname = str(data.get("Username") or data.get("username") or "").strip()
    return uid, uname


def read_cookie_from_sqlite(db_path: str) -> str:
    """Extract .ROBLOSECURITY value from Chromium WebView Cookies SQLite DB if present."""
    try:
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute(
                "SELECT value FROM cookies WHERE name = '.ROBLOSECURITY' AND value != '' LIMIT 1"
            ).fetchone()
            return str(row[0]).strip() if row and row[0] else ""
        finally:
            conn.close()
    except sqlite3.Error:
        return ""


def inject_cookie_into_sqlite(db_path: str, cookie: str, now_unix: float | None = None) -> None:
    """Insert or replace .ROBLOSECURITY for Global & VNG domains in WebView Cookies SQLite DB."""
    clean = normalize_cookie(cookie)
    if not clean:
        raise ValueError("Cookie rỗng.")
    now = time.time() if now_unix is None else now_unix
    base_creation_utc = int((now + WEBKIT_EPOCH_OFFSET) * 1_000_000)
    expires_utc = base_creation_utc + 365 * 86400 * 1_000_000

    conn = sqlite3.connect(db_path)
    try:
        cols_info = conn.execute("PRAGMA table_info(cookies)").fetchall()
        if not cols_info:
            raise ValueError("Bảng 'cookies' không tồn tại trong file SQLite.")

        conn.execute("DELETE FROM cookies WHERE name = '.ROBLOSECURITY'")
        for offset, host_key in enumerate(COOKIE_DOMAINS):
            creation_utc = base_creation_utc + offset
            defaults: dict[str, Any] = {
                "creation_utc": creation_utc,
                "host_key": host_key,
                "top_frame_site_key": "",
                "name": ".ROBLOSECURITY",
                "value": clean,
                "encrypted_value": b"",
                "path": "/",
                "expires_utc": expires_utc,
                "is_secure": 1,
                "is_httponly": 1,
                "last_access_utc": creation_utc,
                "has_expires": 1,
                "is_persistent": 1,
                "priority": 1,
                "samesite": 0,
                "source_scheme": 2,
                "source_port": 443,
                "last_update_utc": creation_utc,
                "source_type": 0,
                "has_cross_site_ancestor": 0,
            }

            col_names: list[str] = []
            col_values: list[Any] = []
            for _, col_name, col_type, _, _, _ in cols_info:
                col_names.append(col_name)
                if col_name in defaults:
                    col_values.append(defaults[col_name])
                else:
                    t_up = (col_type or "").upper()
                    if "INT" in t_up or "REAL" in t_up or "NUM" in t_up:
                        col_values.append(0)
                    elif "BLOB" in t_up:
                        col_values.append(b"")
                    else:
                        col_values.append("")

            placeholders = ", ".join("?" for _ in col_names)
            col_sql = ", ".join(col_names)
            conn.execute(f"INSERT INTO cookies ({col_sql}) VALUES ({placeholders})", col_values)

        conn.commit()
        conn.execute("PRAGMA journal_mode = DELETE")
    finally:
        conn.close()


def parse_gofile_id(raw_url: str) -> str:
    """Extract Gofile folder/content ID from a Gofile URL or bare ID."""
    raw = raw_url.strip().strip("\"'")
    if not raw:
        raise ValueError("Link Gofile không được để trống.")
    if re.fullmatch(r"[A-Za-z0-9_-]{4,64}", raw):
        return raw
    candidate = raw if "://" in raw else f"https://{raw}"
    parsed = urllib.parse.urlparse(candidate)
    if "gofile.io" not in parsed.netloc.lower():
        raise ValueError("Link không phải của gofile.io.")
    match = re.search(r"/d/([A-Za-z0-9_-]+)", parsed.path)
    if not match:
        raise ValueError("Không tìm thấy mã thư mục (/d/...) trong link Gofile.")
    return match.group(1)


def gofile_generate_wt(
    account_token: str,
    user_agent: str = GOFILE_USER_AGENT,
    salt: str = GOFILE_WT_SALT,
    now_unix: float | None = None,
) -> str:
    """Compute Gofile X-Website-Token for the active 4-hour time slot."""
    slot = int(time.time() if now_unix is None else now_unix) // 14400
    raw = f"{user_agent}::en-US::{account_token}::{slot}::{salt}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def gofile_create_guest_account(timeout: float = 12.0) -> str:
    """Request a temporary Gofile guest account token."""
    req = urllib.request.Request(
        f"{GOFILE_API_BASE}/accounts",
        data=b"{}",
        headers={
            "User-Agent": GOFILE_USER_AGENT,
            "Content-Type": "application/json",
            "Accept": "*/*",
            "Origin": "https://gofile.io",
            "Referer": "https://gofile.io/",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("status") != "ok":
        raise RuntimeError(f"Không tạo được guest token Gofile: {payload.get('status')}")
    token = (payload.get("data") or {}).get("token", "")
    if not token:
        raise RuntimeError("Gofile không trả về token.")
    return str(token)


def gofile_list_files(
    url_or_id: str,
    password: str = "",
    timeout: float = 15.0,
) -> tuple[str, list[dict[str, Any]]]:
    """
    List files inside a Gofile folder (supports SHA-256 password),
    sorted naturally (clone 1, clone 2, ...).
    Returns (account_token, list_of_file_dicts).
    """
    content_id = parse_gofile_id(url_or_id)
    token = gofile_create_guest_account(timeout=timeout)
    wt = gofile_generate_wt(token)

    query: dict[str, str] = {"cache": "true"}
    if password:
        query["password"] = hashlib.sha256(password.encode("utf-8")).hexdigest()

    url = f"{GOFILE_API_BASE}/contents/{urllib.parse.quote(content_id)}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": GOFILE_USER_AGENT,
            "Authorization": f"Bearer {token}",
            "X-Website-Token": wt,
            "X-BL": "en-US",
            "Accept": "*/*",
            "Origin": "https://gofile.io",
            "Referer": "https://gofile.io/",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(body)
            status = err_json.get("status", f"HTTP {exc.code}")
        except ValueError:
            status = f"HTTP {exc.code}"
        raise RuntimeError(_translate_gofile_error(status)) from exc

    status = payload.get("status", "")
    if status != "ok":
        raise RuntimeError(_translate_gofile_error(status))

    data = payload.get("data") or {}
    raw_children = data.get("children") or data.get("contents") or {}
    files: list[dict[str, Any]] = []
    if isinstance(raw_children, dict):
        items = list(raw_children.values())
    elif isinstance(raw_children, list):
        items = raw_children
    else:
        items = []

    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "file" and item.get("link"):
            files.append(
                {
                    "id": str(item.get("id", "")),
                    "name": str(item.get("name", "unknown.apk")),
                    "size": int(item.get("size", 0) or 0),
                    "link": str(item["link"]),
                }
            )
    files.sort(key=lambda f: natural_sort_key(f["name"]))
    return token, files


def _translate_gofile_error(status: str) -> str:
    mapping = {
        "error-passwordRequired": "Thư mục Gofile có mật khẩu — vui lòng nhập mật khẩu.",
        "error-passwordWrong": "Sai mật khẩu Gofile.",
        "error-notFound": "Link Gofile không tồn tại hoặc đã hết hạn.",
        "error-rateLimit": "Gofile đang giới hạn tốc độ, thử lại sau ít phút.",
        "error-notPremium": "Gofile từ chối token truy cập (error-notPremium).",
    }
    return mapping.get(status, f"Gofile lỗi: {status}")


def format_size_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def gofile_download_file(
    url: str,
    dest_path: str,
    account_token: str,
    expected_size: int = 0,
    timeout: float = 60.0,
) -> None:
    """Stream-download a file from Gofile with progress output."""
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    part_path = f"{dest_path}.part"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": GOFILE_USER_AGENT,
            "Cookie": f"accountToken={account_token}",
            "Referer": "https://gofile.io/",
            "Accept": "*/*",
        },
        method="GET",
    )
    downloaded = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        total = expected_size or int(resp.headers.get("Content-Length") or 0)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "text/html" in ctype:
            raise RuntimeError("Server Gofile trả về trang HTML thay vì file tải.")
        with open(part_path, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    pct = min(100, int(downloaded * 100 / total))
                    sys.stdout.write(
                        f"\r  Đang tải: {format_size_mb(downloaded)} / {format_size_mb(total)} ({pct}%)"
                    )
                else:
                    sys.stdout.write(f"\r  Đang tải: {format_size_mb(downloaded)}")
                sys.stdout.flush()
    print()
    os.replace(part_path, dest_path)


DISCONNECT_LOG_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Client:Disconnect\b", re.I), "Client:Disconnect"),
    (re.compile(r"Sending disconnect with reason", re.I), "disconnect reason"),
    (re.compile(r"Connection lost\b", re.I), "Connection lost"),
    (re.compile(r"Disconnected from (?:server|game)", re.I), "Disconnected from server"),
    (
        re.compile(r"ErrorPrompt.*(?:277|267|279|268|278|266|272|529|772|773|292)", re.I),
        "ErrorPrompt disconnect",
    ),
    (re.compile(r"Lost connection to the game server", re.I), "Lost connection"),
    (re.compile(r"Same account launched", re.I), "Same account launched"),
    (re.compile(r"You were kicked from this experience", re.I), "Kicked from experience"),
)


RECONNECT_LOG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Connection accepted", re.I),
    re.compile(r"Joining game", re.I),
    re.compile(r"Successfully connected", re.I),
    re.compile(r"Entering game", re.I),
    re.compile(r"Client:Connect\b", re.I),
)


def detect_disconnect_in_log_text(log_text: str) -> str | None:
    """
    Return short reason string if Roblox log tail ends in a disconnect/kick state.
    If a subsequent connect/join line appears after a disconnect (e.g. teleport), returns None.
    """
    last_disconnect: str | None = None
    for line in log_text.splitlines():
        if any(p.search(line) for p in RECONNECT_LOG_PATTERNS):
            last_disconnect = None
            continue
        for pattern, reason in DISCONNECT_LOG_PATTERNS:
            if pattern.search(line):
                last_disconnect = reason
                break
    return last_disconnect


def fetch_roblox_presence(user_ids: list[int], timeout: float = 10.0) -> dict[int, int]:
    """
    Query Roblox public Presence API.
    Returns mapping {user_id: userPresenceType} where:
    0=Offline, 1=Online, 2=InGame, 3=InStudio.
    """
    clean_ids = sorted({int(uid) for uid in user_ids if int(uid) > 0})
    if not clean_ids:
        return {}
    payload = json.dumps({"userIds": clean_ids}).encode("utf-8")
    req = urllib.request.Request(
        PRESENCE_API_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "TermuxRobloxSVVTool/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    result: dict[int, int] = {}
    for entry in data.get("userPresences", []):
        uid = entry.get("userId")
        ptype = entry.get("userPresenceType")
        if uid is not None and ptype is not None:
            result[int(uid)] = int(ptype)
    return result


def get_enabled_tabs(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    return [t for t in cfg.get("tabs", []) if t.get("enabled", True) and t.get("package")]


def resolve_tab_svv(tab: dict[str, Any], cfg: dict[str, Any]) -> ParsedSVV:
    link = (tab.get("svv_override") or "").strip() or (cfg.get("svv_link") or "").strip()
    if not link:
        raise ValueError(f"No SVV link configured (tab: {tab.get('package')}).")
    return parse_svv_link(link, follow_redirects=True)


def format_tab_name(tab: dict[str, Any], index: int = 1) -> str:
    """Return user-facing tab display name: logged Roblox username, clone label, or Tab N."""
    uname = (tab.get("username") or "").strip()
    if uname:
        return uname
    lbl = (tab.get("label") or "").strip()
    if lbl and lbl != tab.get("package"):
        return f"{lbl} (Chưa log acc)"
    return f"Tab {index} (Chưa log acc)"


def join_single_tab(executor: AndroidExecutor, tab: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Force-stop (if enabled) and launch a single Roblox tab into its SVV."""
    pkg = tab["package"]
    label = format_tab_name(tab)
    svv = resolve_tab_svv(tab, cfg)
    uri = svv.get_uri(cfg.get("uri_mode", "roblox_uri"))

    if cfg.get("force_stop_before_join", True):
        ok_stop, stop_err = executor.force_stop(pkg)
        if not ok_stop:
            log(f"{label}: force-stop warning: {stop_err}", "WARN")
        post_stop = float(cfg.get("post_stop_delay_sec", 1.5))
        if post_stop > 0:
            time.sleep(post_stop)

    ok_launch, detail = executor.launch_uri(pkg, uri)
    if ok_launch:
        log(f"{label} -> joined SVV ({svv.kind})", "OK")
        return True
    log(f"{label} -> launch failed: {detail}", "ERR")
    return False


def join_all_tabs(executor: AndroidExecutor, cfg: dict[str, Any]) -> tuple[int, int]:
    """Launch all enabled tabs into the configured SVV sequentially."""
    tabs = get_enabled_tabs(cfg)
    if not tabs:
        log("No enabled tabs found. Scan/select Roblox packages first.", "WARN")
        return 0, 0

    delay = max(0.0, float(cfg.get("launch_delay_sec", 5.0)))
    success = 0
    for idx, tab in enumerate(tabs):
        try:
            if join_single_tab(executor, tab, cfg):
                success += 1
        except ValueError as exc:
            log(str(exc), "ERR")
            break
        if idx < len(tabs) - 1 and delay > 0:
            time.sleep(delay)
    return success, len(tabs)


def stop_all_tabs(executor: AndroidExecutor, cfg: dict[str, Any]) -> None:
    """Force-stop all enabled tabs."""
    tabs = get_enabled_tabs(cfg)
    if not tabs:
        log("No enabled tabs configured.", "WARN")
        return
    for idx, tab in enumerate(tabs, 1):
        pkg = tab["package"]
        label = format_tab_name(tab, idx)
        ok, err = executor.force_stop(pkg)
        if ok:
            log(f"Stopped {label}", "OK")
        else:
            log(f"Failed to stop {label}: {err}", "ERR")


def _evaluate_tab_health(
    executor: AndroidExecutor,
    tab: dict[str, Any],
    idx: int,
    now_mono: float,
    last_join_mono: float,
    last_join_wall: float,
    startup_grace: float,
    rejoin_interval: float,
    use_app_logs: bool,
    use_presence: bool,
    presence_map: dict[int, int],
    ever_seen_ingame: dict[str, bool],
    offline_strikes: dict[str, int],
    offline_strikes_limit: int,
) -> str | None:
    """Check whether a tab crashed, disconnected, or reached scheduled rejoin. Returns reason or None."""
    pkg = tab["package"]
    label = format_tab_name(tab, idx)
    since_join = now_mono - last_join_mono

    if not executor.is_package_running(pkg):
        # Double-check briefly to avoid false crash triggers during activity transitions
        time.sleep(1.5)
        if not executor.is_package_running(pkg):
            return "tab bị crash / đã tắt"

    if use_app_logs and since_join >= startup_grace:
        log_reason = executor.check_tab_disconnect_log(pkg, last_join_wall + 15.0)
        if log_reason:
            return f"dính lỗi disconnect ({log_reason})"

    if rejoin_interval > 0 and since_join >= rejoin_interval:
        return f"đến chu kỳ rejoin ({rejoin_interval:.0f}s)"

    if use_presence and tab.get("user_id") and since_join >= startup_grace:
        uid = int(tab["user_id"])
        if uid in presence_map:
            ptype = presence_map[uid]
            if ptype == 2:
                ever_seen_ingame[pkg] = True
                offline_strikes[pkg] = 0
            elif ptype == 1 or (ptype == 0 and ever_seen_ingame.get(pkg, False)):
                offline_strikes[pkg] = offline_strikes.get(pkg, 0) + 1
                state_name = "Online ngoài sảnh" if ptype == 1 else "Offline"
                log(
                    f"{label}: trạng thái={state_name} (không ở trong game), "
                    f"lần {offline_strikes[pkg]}/{offline_strikes_limit}",
                    "WARN",
                )
                if offline_strikes[pkg] >= offline_strikes_limit:
                    return f"disconnect ({state_name} {offline_strikes_limit} lần)"
    return None


def watch_loop(executor: AndroidExecutor, cfg: dict[str, Any], join_on_start: bool = True) -> None:
    """Continuously scan enabled tabs; force-stop and relaunch SVV on crash or disconnect."""
    tabs = get_enabled_tabs(cfg)
    if not tabs:
        log("Chưa chọn tab nào để theo dõi.", "WARN")
        return

    for tab in tabs:
        resolve_tab_svv(tab, cfg)  # Validate upfront before entering loop

    # Try filling missing user_id upfront so Presence API disconnect detection works automatically
    if executor.resolved_mode == "root":
        for tab in tabs:
            if not tab.get("user_id"):
                st_uid, st_name = executor.read_app_storage_user(tab["package"])
                if st_uid:
                    tab["user_id"] = st_uid
                if st_name and not tab.get("username"):
                    tab["username"] = st_name

    wd = cfg.get("watchdog", {})
    check_interval = max(3.0, float(wd.get("check_interval_sec", 8.0)))
    startup_grace = max(5.0, float(wd.get("startup_grace_sec", 60.0)))
    rejoin_interval = max(0.0, float(wd.get("rejoin_interval_sec", 0.0)))
    use_presence = bool(wd.get("check_presence_api", True))
    use_app_logs = bool(wd.get("check_app_logs", True))
    offline_strikes_limit = max(1, int(wd.get("presence_offline_strikes", 4)))
    launch_delay = max(0.0, float(cfg.get("launch_delay_sec", 5.0)))
    post_stop_delay = max(0.5, float(cfg.get("post_stop_delay_sec", 1.5)))

    last_join_mono: dict[str, float] = {}
    last_join_wall: dict[str, float] = {}
    ever_seen_ingame: dict[str, bool] = {}
    offline_strikes: dict[str, int] = {t["package"]: 0 for t in tabs}

    log(
        f"Bắt đầu Auto-Rejoin | mode={executor.resolved_mode} | "
        f"tabs={len(tabs)} | quét={check_interval:.0f}s | presence={use_presence}",
        "INFO",
    )
    print(Colors.fmt("Nhấn Ctrl+C để dừng Auto-Rejoin và quay lại menu.", Colors.DIM))

    now_mono = time.monotonic()
    now_wall = time.time()
    if join_on_start:
        for idx, tab in enumerate(tabs):
            pkg = tab["package"]
            if executor.is_package_running(pkg):
                last_join_mono[pkg] = now_mono - (startup_grace / 2.0)
                last_join_wall[pkg] = now_wall
            else:
                if join_single_tab(executor, tab, cfg):
                    last_join_mono[pkg] = time.monotonic()
                    last_join_wall[pkg] = time.time()
                else:
                    last_join_mono[pkg] = 0.0
                    last_join_wall[pkg] = 0.0
                if idx < len(tabs) - 1 and launch_delay > 0:
                    time.sleep(launch_delay)
    else:
        for tab in tabs:
            pkg = tab["package"]
            last_join_mono[pkg] = now_mono
            last_join_wall[pkg] = now_wall

    try:
        while True:
            time.sleep(check_interval)
            now_mono = time.monotonic()

            presence_map: dict[int, int] = {}
            if use_presence:
                uids = [int(t["user_id"]) for t in tabs if t.get("user_id")]
                if uids:
                    try:
                        presence_map = fetch_roblox_presence(uids)
                    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                        log(f"Bỏ qua check Presence API ({exc})", "WARN")

            rejoined_any = False
            for idx, tab in enumerate(tabs, 1):
                pkg = tab["package"]
                label = format_tab_name(tab, idx)
                reason = _evaluate_tab_health(
                    executor=executor,
                    tab=tab,
                    idx=idx,
                    now_mono=now_mono,
                    last_join_mono=last_join_mono.get(pkg, 0.0),
                    last_join_wall=last_join_wall.get(pkg, 0.0),
                    startup_grace=startup_grace,
                    rejoin_interval=rejoin_interval,
                    use_app_logs=use_app_logs,
                    use_presence=use_presence,
                    presence_map=presence_map,
                    ever_seen_ingame=ever_seen_ingame,
                    offline_strikes=offline_strikes,
                    offline_strikes_limit=offline_strikes_limit,
                )
                if reason:
                    rejoined_any = True
                    log(f"{label}: {reason} -> đang tắt tab & bật lại SVV...", "WARN")
                    executor.force_stop(pkg)
                    time.sleep(post_stop_delay)
                    relaunch_cfg = dict(cfg, force_stop_before_join=False)
                    if join_single_tab(executor, tab, relaunch_cfg):
                        last_join_mono[pkg] = time.monotonic()
                        last_join_wall[pkg] = time.time()
                        ever_seen_ingame[pkg] = False
                        offline_strikes[pkg] = 0
                    if launch_delay > 0:
                        time.sleep(launch_delay)

            if not rejoined_any:
                log(f"Đang quét {len(tabs)} tab: hoạt động bình thường.", "INFO")
    except KeyboardInterrupt:
        print()
        log("Đã dừng Auto-Rejoin.", "INFO")


# ---------------------------------------------------------------------------
# Interactive TUI Menu
# ---------------------------------------------------------------------------

def _drain_crlf_remainder(fd: int, timeout: float = 0.05) -> None:
    """Drain stray \\r or \\n left behind when an Android/cloud-phone Enter key sends CRLF."""
    try:
        import fcntl  # noqa: PLC0415
        import select  # noqa: PLC0415
        import struct  # noqa: PLC0415
        import termios  # noqa: PLC0415

        while True:
            ready, _, _ = select.select([fd], [], [], timeout)
            if not ready:
                break
            buf = fcntl.ioctl(fd, termios.FIONREAD, b"\x00\x00\x00\x00")
            avail = struct.unpack("i", buf)[0]
            if not (1 <= avail <= 2):
                break
            extra = os.read(fd, avail)
            if extra.strip(b"\r\n"):
                break
            timeout = 0.01
    except Exception:
        pass


def prompt_input(prompt: str = "", allow_empty: bool = True) -> str:
    """
    Read one line from the user safely on Android/Termux.
    Bypasses Python's buffered sys.stdin on POSIX TTYs so CRLF double-Enter
    events from cloud-phone keyboards cannot skip prompts.
    """
    if os.name == "nt" or not sys.stdin.isatty():
        while True:
            val = input(prompt)
            if allow_empty or val.strip():
                return val

    restore_tty()
    fd = sys.stdin.fileno()
    _drain_crlf_remainder(fd, timeout=0.0)

    while True:
        if prompt:
            sys.stdout.write(prompt)
            sys.stdout.flush()

        data = os.read(fd, 4096)
        if not data:
            raise EOFError
        text = data.decode("utf-8", errors="replace")
        text = text.replace("\x1b[200~", "").replace("\x1b[201~", "")
        line = text.split("\n", 1)[0].rstrip("\r")
        _drain_crlf_remainder(fd, timeout=0.05)
        if allow_empty or line.strip():
            return line


def clear_screen() -> None:
    restore_tty()
    if sys.stdout.isatty():
        if os.name == "nt":
            os.system("cls")
        else:
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.flush()


def pause() -> None:
    prompt_input(Colors.fmt("\nPress Enter to continue...", Colors.DIM))


def parse_tab_selection(selection: str, total: int) -> list[int]:
    """
    Parse user tab selection into 0-based indices.
    Supports 'all', 'a', empty string (all), comma/space lists ('1,3'), and ranges ('1-4').
    """
    if total <= 0:
        return []
    raw = selection.strip().lower()
    if not raw or raw in ("all", "a", "*"):
        return list(range(total))

    chosen: list[int] = []
    seen: set[int] = set()
    for token in re.split(r"[,\s]+", raw):
        if not token:
            continue
        range_match = re.fullmatch(r"(\d+)-(\d+)", token)
        if range_match:
            start_i, end_i = int(range_match.group(1)), int(range_match.group(2))
            step = 1 if start_i <= end_i else -1
            for num in range(start_i, end_i + step, step):
                idx = num - 1
                if 0 <= idx < total and idx not in seen:
                    seen.add(idx)
                    chosen.append(idx)
        elif token.isdigit():
            idx = int(token) - 1
            if 0 <= idx < total and idx not in seen:
                seen.add(idx)
                chosen.append(idx)
    return chosen


def print_banner(cfg: dict[str, Any], executor: AndroidExecutor) -> None:
    clear_screen()
    tabs = cfg.get("tabs", [])
    enabled_tabs = get_enabled_tabs(cfg)
    svv_raw = (cfg.get("svv_link") or "").strip()
    svv_status = Colors.fmt("Chưa gắn link SVV", Colors.RED)
    if svv_raw:
        try:
            parsed = parse_svv_link(svv_raw)
            svv_status = Colors.fmt(f"{parsed.kind}: {svv_raw[:52]}", Colors.GREEN)
        except ValueError:
            svv_status = Colors.fmt(f"Link lỗi: {svv_raw[:40]}", Colors.YELLOW)

    if enabled_tabs:
        preview_names = ", ".join(format_tab_name(t, i) for i, t in enumerate(enabled_tabs[:3], 1))
        if len(enabled_tabs) > 3:
            preview_names += f", +{len(enabled_tabs) - 3} tab"
        tabs_status = Colors.fmt(f"{len(enabled_tabs)}/{len(tabs)} đang bật", Colors.GREEN) + f" ({preview_names})"
    else:
        tabs_status = Colors.fmt("Chưa chọn tab nào", Colors.YELLOW)

    term_cols = shutil.get_terminal_size((80, 24)).columns
    art = BANNER_WIDE if term_cols >= 92 else BANNER_STACKED
    line_width = min(max(len(art[0]), 62), max(term_cols - 1, 40))

    print(Colors.fmt("=" * line_width, Colors.CYAN))
    for art_line in art:
        print(Colors.fmt(art_line, Colors.BOLD, Colors.CYAN))
    print(Colors.fmt(f"  {APP_NAME} v{VERSION}", Colors.BOLD, Colors.WHITE))
    print(Colors.fmt("=" * line_width, Colors.CYAN))
    print(f"  Chế độ   : {Colors.fmt(executor.resolved_mode, Colors.GREEN)}")
    print(f"  Link SVV : {svv_status}")
    print(f"  Tab chọn : {tabs_status}")
    print(Colors.fmt("-" * line_width, Colors.DIM))


def _detect_accounts_for_found(
    executor: AndroidExecutor,
    found: list[tuple[str, str]],
    existing_by_pkg: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Enrich discovered packages with logged-in Roblox usernames/user_ids when Root is available."""
    entries: list[dict[str, Any]] = []
    for idx, (pkg, clone_label) in enumerate(found, 1):
        prev = existing_by_pkg.get(pkg, {})
        uname = (prev.get("username") or "").strip()
        uid = prev.get("user_id")
        if executor.resolved_mode == "root":
            ck = executor.read_logged_cookie(pkg)
            if ck:
                try:
                    live_uid, live_name, _ = verify_roblox_cookie(ck, timeout=6.0)
                    uid, uname = live_uid, live_name
                except (ValueError, urllib.error.URLError):
                    pass
            if not uname:
                st_uid, st_name = executor.read_app_storage_user(pkg)
                if st_name:
                    uname = st_name
                if st_uid and not uid:
                    uid = st_uid
        entries.append(
            {
                "package": pkg,
                "label": clone_label or prev.get("label") or f"Tab {idx}",
                "username": uname,
                "user_id": uid,
            }
        )
    return entries


def menu_scan_packages(cfg: dict[str, Any], executor: AndroidExecutor, cfg_path: str) -> bool:
    print("\n--- Chọn Tab Roblox ---")
    keywords = list(
        dict.fromkeys(cfg.get("package_keywords", []) + DEFAULT_CONFIG["package_keywords"])
    )

    found: list[tuple[str, str]] = []
    try:
        found = executor.discover_roblox_tabs(keywords)
        if not found:
            log("Không thấy app nhận roblox://, đang liệt kê toàn bộ app cài ngoài...", "WARN")
            found = [(p, executor.get_clone_label(p)) for p in executor.list_packages([], third_party_only=True)]
    except RuntimeError as exc:
        log(str(exc), "ERR")
        if executor.resolved_mode == "direct":
            log("Máy chưa có Root (su) hoặc Shizuku (rish) nên Android chặn quét app.", "WARN")

    if not found:
        manual = prompt_input(
            "Nhập tên package (vd: vip.hfyphqvv, 0 = quay lại): ",
            allow_empty=False,
        ).strip()
        if manual.lower() in ("0", "q", "back"):
            return False
        found = [(p.strip(), "") for p in manual.split(",") if p.strip()]
        if not found:
            return False

    existing_by_pkg = {t["package"]: t for t in cfg.get("tabs", []) if t.get("package")}
    existing_enabled = {
        t["package"] for t in cfg.get("tabs", []) if t.get("package") and t.get("enabled", True)
    }
    log("Đang kiểm tra tài khoản đã đăng nhập trong từng tab...", "INFO")
    entries = _detect_accounts_for_found(executor, found, existing_by_pkg)

    while True:
        print()
        for i, item in enumerate(entries, 1):
            mark = Colors.fmt("[*]", Colors.GREEN) if item["package"] in existing_enabled else "[ ]"
            display = format_tab_name(item, i)
            print(f"  {i}. {mark} {display}")

        print()
        selection = prompt_input(
            "Chọn tab (vd: 1,2 | 1-3 | all | xem = hiện tất cả app | 0 = quay lại): ",
            allow_empty=False,
        ).strip()
        if selection.lower() in ("0", "q", "back"):
            return False
        if selection.lower() in ("xem", "apps", "tatca"):
            try:
                all_apps = executor.list_packages([], third_party_only=True)
                if all_apps:
                    found = [(p, executor.get_clone_label(p)) for p in all_apps]
                    entries = _detect_accounts_for_found(executor, found, existing_by_pkg)
                else:
                    log("Không lấy được danh sách app (-3).", "WARN")
            except RuntimeError as exc:
                log(str(exc), "ERR")
            continue

        indices = parse_tab_selection(selection, len(entries))
        if indices:
            break
        log("Số tab không hợp lệ, nhập lại (vd: 1,2 hoặc all).", "WARN")

    selected_items = [entries[i] for i in indices]

    new_tabs: list[dict[str, Any]] = []
    for item in selected_items:
        prev = existing_by_pkg.get(item["package"], {})
        new_tabs.append(
            {
                "package": item["package"],
                "label": item["label"],
                "enabled": True,
                "user_id": item["user_id"],
                "username": item["username"],
                "svv_override": prev.get("svv_override", ""),
            }
        )
    cfg["tabs"] = new_tabs
    save_config(cfg, cfg_path)
    log(f"Đã lưu {len(new_tabs)} tab.", "OK")
    return True


def menu_set_svv(cfg: dict[str, Any], cfg_path: str) -> bool:
    current = (cfg.get("svv_link") or "").strip()
    print("\n--- Gắn / Đổi Link SVV ---")
    print(f"Hiện tại: {current if current else '(Chưa có)'}")
    print()
    while True:
        link = prompt_input(
            "Dán link SVV (0 = quay lại | xoa = xóa): ",
            allow_empty=False,
        ).strip(" \t\"'")
        if link.lower() in ("0", "q", "back"):
            return False
        if link.lower() in ("xoa", "clear"):
            cfg["svv_link"] = ""
            save_config(cfg, cfg_path)
            log("Đã xóa link SVV.", "OK")
            return True
        try:
            parsed = parse_svv_link(link, follow_redirects=True)
            break
        except ValueError as exc:
            log(str(exc), "ERR")
    if parsed.kind == "place_only":
        log("Cảnh báo: link thiếu mã Server VIP — sẽ vào server thường.", "WARN")
    cfg["svv_link"] = link
    save_config(cfg, cfg_path)
    log(f"Đã lưu link SVV ({parsed.kind}).", "OK")
    return True


def _ensure_ready_for_join(executor: AndroidExecutor, cfg: dict[str, Any], cfg_path: str) -> bool:
    """Ensure at least one tab is enabled and required SVV link is configured."""
    if not get_enabled_tabs(cfg):
        if not menu_scan_packages(cfg, executor, cfg_path):
            return False
    tabs_enabled = get_enabled_tabs(cfg)
    if not tabs_enabled:
        return False
    needs_global = any(not (t.get("svv_override") or "").strip() for t in tabs_enabled)
    if needs_global and not (cfg.get("svv_link") or "").strip():
        return menu_set_svv(cfg, cfg_path)
    return True


def _apply_cookie_to_tab(
    executor: AndroidExecutor,
    tab: dict[str, Any],
    raw_cookie: str,
    cfg: dict[str, Any],
    cfg_path: str,
) -> bool:
    """Verify a cookie against Roblox API and inject it into the tab's app data."""
    label = format_tab_name(tab)
    clean = normalize_cookie(raw_cookie)
    try:
        uid, username, _ = verify_roblox_cookie(clean)
    except ValueError as exc:
        log(f"{label}: {exc}", "ERR")
        return False
    except urllib.error.URLError as exc:
        log(f"{label}: Không check được API ({exc}), thử ghi cookie trực tiếp...", "WARN")
        uid, username = tab.get("user_id"), tab.get("username", "")

    ok, detail = executor.inject_roblox_cookie(tab["package"], clean)
    if not ok:
        log(f"{label}: {detail}", "ERR")
        return False

    if uid:
        tab["user_id"] = uid
    if username:
        tab["username"] = username
    save_config(cfg, cfg_path)
    acc_info = f"{username} (uid={uid})" if username else "OK"
    log(f"Đã log acc: {acc_info}", "OK")
    return True


def menu_login_cookies(executor: AndroidExecutor, cfg: dict[str, Any], cfg_path: str) -> None:
    print("\n--- Log Acc = Cookie Cho Mỗi Tab ---")
    if executor.resolved_mode != "root":
        log("Tính năng ghi cookie vào /data/data/<package> cần quyền Root (su).", "ERR")
        pause()
        return

    tabs = get_enabled_tabs(cfg)
    if not tabs:
        if not menu_scan_packages(cfg, executor, cfg_path):
            return
        tabs = get_enabled_tabs(cfg)
        if not tabs:
            return

    while True:
        print()
        for i, tab in enumerate(tabs, 1):
            uname = tab.get("username") or ""
            uid = tab.get("user_id")
            if uname:
                acc_text = Colors.fmt(f"{uname} (uid={uid})", Colors.GREEN)
            else:
                acc_text = Colors.fmt(format_tab_name(tab, i), Colors.YELLOW)
            print(f"  {i}. {acc_text}")

        print()
        pick = prompt_input(
            "Chọn tab (vd: 1 | 1,2 | all = nhập từng tab | file = nạp txt | 0 = quay lại): ",
            allow_empty=False,
        ).strip()
        low = pick.lower()
        if low in ("0", "q", "back"):
            return

        if low == "file":
            fpath = prompt_input("Đường dẫn file cookies.txt (0 = hủy): ", allow_empty=False).strip(" \t\"'")
            if fpath.lower() in ("0", "q", "back"):
                continue
            fpath = os.path.expanduser(fpath)
            if not os.path.isfile(fpath):
                log(f"Không tìm thấy file: {fpath}", "ERR")
                continue
            with open(fpath, "r", encoding="utf-8", errors="replace") as f:
                cookies = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
            if not cookies:
                log("File trống, không có cookie nào.", "WARN")
                continue
            for tab, ck in zip(tabs, cookies):
                _apply_cookie_to_tab(executor, tab, ck, cfg, cfg_path)
            pause()
            continue

        indices = parse_tab_selection(pick, len(tabs))
        if not indices:
            log("Lựa chọn không hợp lệ.", "WARN")
            continue

        for idx in indices:
            tab = tabs[idx]
            label = format_tab_name(tab, idx + 1)
            while True:
                raw_ck = prompt_input(
                    f"Dán cookie cho {label} (skip = bỏ qua | 0 = dừng): ",
                    allow_empty=False,
                ).strip()
                if raw_ck.lower() in ("0", "q", "back"):
                    return
                if raw_ck.lower() == "skip":
                    break
                if _apply_cookie_to_tab(executor, tab, raw_ck, cfg, cfg_path):
                    break


def menu_gofile_downloader(executor: AndroidExecutor, cfg_path: str) -> None:
    print("\n--- Tải Clone Roblox (Gofile) ---")
    url = prompt_input("Link Gofile chứa file (0 = quay lại): ", allow_empty=False).strip()
    if url.lower() in ("0", "q", "back"):
        return

    password = prompt_input("Mật khẩu (Enter nếu không có): ", allow_empty=True).strip()

    log("Đang quét danh sách file trên Gofile...", "INFO")
    try:
        token, files = gofile_list_files(url, password=password)
    except (ValueError, RuntimeError, urllib.error.URLError) as exc:
        log(str(exc), "ERR")
        pause()
        return

    if not files:
        log("Không tìm thấy file nào trong link Gofile này.", "WARN")
        pause()
        return

    print(f"\nTìm thấy {len(files)} file:")
    for i, item in enumerate(files, 1):
        size_str = format_size_mb(item["size"]) if item["size"] else "?"
        print(f"  {i}. {item['name']} ({size_str})")

    print()
    while True:
        sel = prompt_input(
            "Chọn tải từ clone nào đến clone nào (vd: 1-5 | 1,3 | all | 0 = quay lại): ",
            allow_empty=False,
        ).strip()
        if sel.lower() in ("0", "q", "back"):
            return
        indices = parse_tab_selection(sel, len(files))
        if indices:
            break
        log("Lựa chọn không hợp lệ, nhập lại (vd: 1-5 hoặc all).", "WARN")

    save_dir = get_clone_files_dir(cfg_path)
    downloaded_apks: list[str] = []
    for idx in indices:
        item = files[idx]
        dest = os.path.join(save_dir, os.path.basename(item["name"]))
        log(f"Bắt đầu tải [{idx + 1}] {item['name']} ...", "INFO")
        try:
            gofile_download_file(item["link"], dest, token, expected_size=item["size"])
            log(f"Đã tải xong: {dest}", "OK")
            if dest.lower().endswith(".apk"):
                downloaded_apks.append(dest)
        except (RuntimeError, OSError, urllib.error.URLError) as exc:
            log(f"Lỗi tải {item['name']}: {exc}", "ERR")

    if downloaded_apks and executor.resolved_mode in ("root", "shizuku"):
        ans = prompt_input("\nCài đặt tự động các APK vừa tải? (y/n): ", allow_empty=False).strip().lower()
        if ans in ("y", "yes", "co"):
            installed_apks: list[str] = []
            for apk_path in downloaded_apks:
                log(f"Đang cài {os.path.basename(apk_path)} ...", "INFO")
                ok, detail = executor.install_apk(apk_path)
                if ok:
                    log(f"Cài xong: {os.path.basename(apk_path)}", "OK")
                    installed_apks.append(apk_path)
                else:
                    log(f"Cài lỗi {os.path.basename(apk_path)}: {detail}", "ERR")
            if installed_apks:
                del_ans = prompt_input(
                    "Xoá luôn file APK vừa cài cho nhẹ máy? (y/n): ",
                    allow_empty=False,
                ).strip().lower()
                if del_ans in ("y", "yes", "co"):
                    for apk_path in installed_apks:
                        try:
                            os.remove(apk_path)
                            log(f"Đã xoá file: {os.path.basename(apk_path)}", "OK")
                        except OSError as exc:
                            log(f"Không xoá được {os.path.basename(apk_path)}: {exc}", "WARN")
    elif downloaded_apks:
        log(f"APK đã lưu tại: {save_dir}", "INFO")
    pause()


def get_clone_files_dir(cfg_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(cfg_path)), "clones")


def list_downloaded_clone_files(save_dir: str) -> list[tuple[str, int]]:
    """Return sorted list of (full_path, size_bytes) inside the clones download folder."""
    if not os.path.isdir(save_dir):
        return []
    items: list[tuple[str, int]] = []
    for name in os.listdir(save_dir):
        full = os.path.join(save_dir, name)
        if os.path.isfile(full):
            items.append((full, os.path.getsize(full)))
    items.sort(key=lambda item: natural_sort_key(os.path.basename(item[0])))
    return items


def delete_selected_clone_files(files: list[tuple[str, int]], indices: list[int]) -> tuple[int, int]:
    """Delete selected clone files from disk. Returns (deleted_count, total_selected)."""
    deleted = 0
    for idx in indices:
        path = files[idx][0]
        try:
            os.remove(path)
            log(f"Đã xoá file: {os.path.basename(path)}", "OK")
            deleted += 1
        except OSError as exc:
            log(f"Không xoá được {os.path.basename(path)}: {exc}", "ERR")
    return deleted, len(indices)


def uninstall_selected_tabs(
    executor: AndroidExecutor,
    entries: list[dict[str, Any]],
    indices: list[int],
    cfg: dict[str, Any],
    cfg_path: str,
) -> tuple[int, int]:
    """Uninstall selected clone packages and remove them from config.json."""
    removed_pkgs: set[str] = set()
    ok_count = 0
    for idx in indices:
        item = entries[idx]
        pkg = item["package"]
        name = format_tab_name(item, idx + 1)
        ok, detail = executor.uninstall_package(pkg)
        if ok:
            log(f"Đã gỡ tab: {name}", "OK")
            removed_pkgs.add(pkg)
            ok_count += 1
        else:
            log(f"Gỡ lỗi {name}: {detail}", "ERR")
    if removed_pkgs:
        cfg["tabs"] = [t for t in cfg.get("tabs", []) if t.get("package") not in removed_pkgs]
        save_config(cfg, cfg_path)
    return ok_count, len(indices)


def menu_delete_clone_tabs(executor: AndroidExecutor, cfg: dict[str, Any], cfg_path: str) -> None:
    print("\n--- Auto Xoá Tab Clone Đã Cài ---")
    if executor.resolved_mode not in ("root", "shizuku"):
        log("Cần quyền Root (su) hoặc Shizuku (rish) để gỡ app tự động.", "ERR")
        pause()
        return

    keywords = list(dict.fromkeys(cfg.get("package_keywords", []) + DEFAULT_CONFIG["package_keywords"]))
    try:
        found = executor.discover_roblox_tabs(keywords)
    except RuntimeError as exc:
        log(str(exc), "ERR")
        pause()
        return

    if not found:
        log("Không tìm thấy tab Roblox / clone nào đang cài.", "WARN")
        pause()
        return

    existing_by_pkg = {t["package"]: t for t in cfg.get("tabs", []) if t.get("package")}
    entries = _detect_accounts_for_found(executor, found, existing_by_pkg)

    print()
    for i, item in enumerate(entries, 1):
        print(f"  {i}. {format_tab_name(item, i)}")

    print()
    while True:
        sel = prompt_input(
            "Chọn tab muốn gỡ bỏ (vd: 1-5 | 1,3 | all | 0 = quay lại): ",
            allow_empty=False,
        ).strip()
        if sel.lower() in ("0", "q", "back"):
            return
        indices = parse_tab_selection(sel, len(entries))
        if indices:
            break
        log("Lựa chọn không hợp lệ, nhập lại (vd: 1-5 hoặc all).", "WARN")

    confirm = prompt_input(
        f"Xác nhận gỡ {len(indices)} tab đã chọn khỏi máy? (y/n): ",
        allow_empty=False,
    ).strip().lower()
    if confirm not in ("y", "yes", "co"):
        log("Đã huỷ.", "INFO")
        pause()
        return

    ok_count, total = uninstall_selected_tabs(executor, entries, indices, cfg, cfg_path)
    log(f"Hoàn tất gỡ clone: {ok_count}/{total} tab.", "INFO")
    pause()


def menu_delete_clone_files(cfg_path: str) -> None:
    save_dir = get_clone_files_dir(cfg_path)
    print(f"\n--- Xoá File APK Trong {save_dir} ---")
    files = list_downloaded_clone_files(save_dir)
    if not files:
        log("Chưa có file nào trong thư mục clones/.", "WARN")
        pause()
        return

    print()
    for i, (fpath, size) in enumerate(files, 1):
        print(f"  {i}. {os.path.basename(fpath)} ({format_size_mb(size)})")

    print()
    while True:
        sel = prompt_input(
            "Chọn file muốn xoá (vd: 1-5 | 1,3 | all | 0 = quay lại): ",
            allow_empty=False,
        ).strip()
        if sel.lower() in ("0", "q", "back"):
            return
        indices = parse_tab_selection(sel, len(files))
        if indices:
            break
        log("Lựa chọn không hợp lệ, nhập lại (vd: 1-5 hoặc all).", "WARN")

    confirm = prompt_input(
        f"Xác nhận xoá {len(indices)} file đã chọn? (y/n): ",
        allow_empty=False,
    ).strip().lower()
    if confirm not in ("y", "yes", "co"):
        log("Đã huỷ.", "INFO")
        pause()
        return

    deleted, total = delete_selected_clone_files(files, indices)
    log(f"Đã xoá {deleted}/{total} file.", "INFO")
    pause()


def menu_clone_manager(executor: AndroidExecutor, cfg: dict[str, Any], cfg_path: str) -> None:
    while True:
        print("\n--- Tải & Xoá Clone Roblox ---")
        print("  [1] Tải clone từ Gofile (chọn từ clone X -> Y)")
        print("  [2] Auto xoá tab clone đã cài trên máy (chọn tab để gỡ)")
        print("  [3] Xoá file APK đã tải trong thư mục clones/")
        print("  [0] Quay lại")
        print()
        sub = prompt_input("Chọn phím [0-3]: ", allow_empty=False).strip()
        if sub in ("0", "q", "back"):
            return
        if sub == "1":
            menu_gofile_downloader(executor, cfg_path)
        elif sub == "2":
            menu_delete_clone_tabs(executor, cfg, cfg_path)
        elif sub == "3":
            menu_delete_clone_files(cfg_path)


def interactive_menu(cfg: dict[str, Any], cfg_path: str) -> int:
    executor = AndroidExecutor(cfg.get("exec_mode", "auto"))
    while True:
        print_banner(cfg, executor)
        print("  [1] Gắn / Đổi link SVV")
        print("  [2] Chọn tab Roblox (từng tab hoặc ALL)")
        print("  [3] Log acc = Cookie cho mỗi tab")
        print("  [4] Join SVV ngay")
        print("  [5] Auto-Rejoin SVV (treo tự vào lại)")
        print("  [6] Tải / Xoá clone Roblox (Gofile)")
        print("  [0] Thoát")
        print()
        restore_tty()
        try:
            choice = prompt_input("Chọn phím [0-6]: ", allow_empty=False).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if choice == "1":
            if menu_set_svv(cfg, cfg_path):
                time.sleep(0.9)
        elif choice == "2":
            if menu_scan_packages(cfg, executor, cfg_path):
                time.sleep(0.9)
        elif choice == "3":
            menu_login_cookies(executor, cfg, cfg_path)
        elif choice == "4":
            if not _ensure_ready_for_join(executor, cfg, cfg_path):
                continue
            ok, total = join_all_tabs(executor, cfg)
            log(f"Hoàn tất join SVV: {ok}/{total} tab.", "INFO")
            pause()
        elif choice == "5":
            if not _ensure_ready_for_join(executor, cfg, cfg_path):
                continue
            try:
                watch_loop(executor, cfg, join_on_start=True)
            except ValueError as exc:
                log(str(exc), "ERR")
            pause()
        elif choice == "6":
            menu_clone_manager(executor, cfg, cfg_path)
        elif choice == "0":
            return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Termux Multi-Tab Roblox SVV Joiner & Auto-Rejoin Tool",
    )
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG_PATH, help="Path to config.json")
    parser.add_argument("--svv", help="Override SVV link for this run")
    parser.add_argument("--join", action="store_true", help="Join SVV once across all enabled tabs and exit")
    parser.add_argument("--watch", action="store_true", help="Start Auto-Rejoin watchdog loop")
    parser.add_argument("--no-initial-join", action="store_true", help="With --watch, skip initial launch")
    parser.add_argument("--stop", action="store_true", help="Force-stop all enabled tabs and exit")
    parser.add_argument("--scan", action="store_true", help="Scan installed Roblox packages and print them")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.svv:
        parse_svv_link(args.svv, follow_redirects=True)
        cfg["svv_link"] = args.svv

    executor = AndroidExecutor(cfg.get("exec_mode", "auto"))

    if args.scan:
        pkgs = executor.list_packages(cfg.get("package_keywords", ["roblox"]))
        for p in pkgs:
            print(p)
        return 0

    if args.stop:
        stop_all_tabs(executor, cfg)
        return 0

    if args.join:
        ok, total = join_all_tabs(executor, cfg)
        return 0 if (total > 0 and ok == total) else 1

    if args.watch:
        watch_loop(executor, cfg, join_on_start=not args.no_initial_join)
        return 0

    return interactive_menu(cfg, args.config)


if __name__ == "__main__":
    sys.exit(main())
