"""Auto-discovery of local Zotero Desktop profiles and data directories."""

from __future__ import annotations

import configparser
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


def discover_zotero_config() -> dict[str, Any]:
    """Auto-discover Zotero profile settings and data directory."""
    info: dict[str, Any] = {
        "dataDir": None,
        "profileDir": None,
        "baseAttachmentPath": None,
        "localApiEnabledPref": None,
        "httpPort": 23119,
        "appVersion": None,
        "source": None,
    }

    env_dir = os.environ.get("ZOTERO_DATA_DIR", "").strip()
    if env_dir and Path(env_dir).expanduser().exists():
        info["dataDir"] = str(Path(env_dir).expanduser().resolve())
        info["source"] = "ZOTERO_DATA_DIR"

    # Candidate Zotero profile root directories across OSes
    candidates: list[Path] = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / "Zotero" / "Zotero")
    elif sys.platform == "darwin":
        candidates.append(Path.home() / "Library" / "Application Support" / "Zotero")
    else:
        candidates.append(Path.home() / ".zotero" / "zotero")

    profile_dir: Path | None = None
    for root in candidates:
        profiles_ini = root / "profiles.ini"
        if profiles_ini.is_file():
            cp = configparser.RawConfigParser()
            try:
                cp.read(profiles_ini, encoding="utf-8")
                chosen_path: Path | None = None
                for section in cp.sections():
                    if not section.lower().startswith("profile"):
                        continue
                    rel = cp.get(section, "IsRelative", fallback="1").strip() == "1"
                    raw_path = cp.get(section, "Path", fallback="").strip()
                    if not raw_path:
                        continue
                    p = (root / raw_path) if rel else Path(raw_path)
                    if p.is_dir():
                        if cp.get(section, "Default", fallback="0").strip() == "1" or chosen_path is None:
                            chosen_path = p
                profile_dir = chosen_path
            except Exception:
                pass
        if profile_dir is None and (root / "Profiles").is_dir():
            subdirs = [d for d in (root / "Profiles").iterdir() if d.is_dir()]
            if subdirs:
                profile_dir = max(subdirs, key=lambda d: d.stat().st_mtime)
        if profile_dir is not None:
            break

    if profile_dir is not None:
        info["profileDir"] = str(profile_dir)
        prefs_js = profile_dir / "prefs.js"
        if prefs_js.is_file():
            try:
                prefs_text = prefs_js.read_text(encoding="utf-8", errors="replace")
                prefs: dict[str, Any] = {}
                for m in re.finditer(r'user_pref\(\s*"([^"]+)"\s*,\s*(.+?)\s*\)\s*;', prefs_text):
                    key, raw_val = m.group(1), m.group(2)
                    try:
                        prefs[key] = json.loads(raw_val)
                    except Exception:
                        prefs[key] = raw_val.strip('"')

                if info["dataDir"] is None:
                    use_custom = prefs.get("extensions.zotero.useDataDir", False)
                    custom_dir = prefs.get("extensions.zotero.dataDir")
                    if use_custom and isinstance(custom_dir, str) and custom_dir.strip():
                        p = Path(custom_dir)
                        if p.is_dir():
                            info["dataDir"] = str(p)
                            info["source"] = "prefs.js (extensions.zotero.dataDir)"

                base_att = prefs.get("extensions.zotero.baseAttachmentPath")
                if isinstance(base_att, str) and base_att.strip():
                    info["baseAttachmentPath"] = base_att.strip()

                if "extensions.zotero.httpServer.localAPI.enabled" in prefs:
                    info["localApiEnabledPref"] = bool(prefs["extensions.zotero.httpServer.localAPI.enabled"])

                port_val = prefs.get("extensions.zotero.httpServer.port")
                if isinstance(port_val, int) and 1 <= port_val <= 65535:
                    info["httpPort"] = port_val

                ver = prefs.get("extensions.lastAppVersion")
                if isinstance(ver, str):
                    info["appVersion"] = ver
            except Exception:
                pass

    if info["dataDir"] is None:
        default_home = Path.home() / "Zotero"
        if default_home.is_dir():
            info["dataDir"] = str(default_home)
            info["source"] = "default (~/Zotero)"

    return info
