"""Lock-safe read-only SQLite snapshot store and attachment path resolver."""

from __future__ import annotations

import atexit
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from .config import discover_zotero_config


class ZoteroStore:
    """Manages lock-safe read-only snapshots of Zotero's SQLite database and file resolution."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        plugin_data_dir: str | Path | None = None,
    ) -> None:
        self._tmp_dir = Path(tempfile.mkdtemp(prefix="zotero_mcp_"))
        atexit.register(self._cleanup)
        self._cached_sig: tuple[Any, ...] | None = None
        self._snapshot_db: Path = self._tmp_dir / "zotero.sqlite"
        self._config: dict[str, Any] = config if config is not None else discover_zotero_config()
        raw_data_dir = plugin_data_dir or os.environ.get("ZOTERO_PLUGIN_DATA_DIR")
        if raw_data_dir:
            self._plugin_data_dir: Path | None = Path(raw_data_dir).expanduser()
        else:
            self._plugin_data_dir = None

    @property
    def plugin_data_dir(self) -> Path:
        if self._plugin_data_dir is None:
            default_dir = Path.home() / ".gemini" / "antigravity" / "zotero_plugin_data"
            try:
                default_dir.mkdir(parents=True, exist_ok=True)
                self._plugin_data_dir = default_dir
            except OSError:
                self._plugin_data_dir = self._tmp_dir / "plugin_data"
        self._plugin_data_dir.mkdir(parents=True, exist_ok=True)
        return self._plugin_data_dir

    @property
    def tmp_crops_dir(self) -> Path:
        d = self.plugin_data_dir / "tmp_crops"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def reader_state_path(self) -> Path:
        return self.plugin_data_dir / "reader_state.json"

    def _cleanup(self) -> None:
        shutil.rmtree(self._tmp_dir, ignore_errors=True)

    def close(self) -> None:
        """Explicitly remove the temporary snapshot directory."""
        self._cleanup()

    def refresh_config(self) -> dict[str, Any]:
        self._config = discover_zotero_config()
        return self._config

    @property
    def data_dir(self) -> Path:
        cfg = self._config
        if not cfg.get("dataDir"):
            cfg = self.refresh_config()
        data_dir = cfg.get("dataDir")
        if not data_dir:
            raise FileNotFoundError(
                "Could not locate Zotero data directory. Ensure Zotero Desktop is installed "
                "or set the ZOTERO_DATA_DIR environment variable to the folder containing zotero.sqlite."
            )
        p = Path(data_dir)
        if not (p / "zotero.sqlite").is_file():
            raise FileNotFoundError(f"zotero.sqlite not found in Zotero data directory: {p}")
        return p

    def _ensure_snapshot(self) -> Path:
        data_dir = self.data_dir
        src_db = data_dir / "zotero.sqlite"
        src_wal = data_dir / "zotero.sqlite-wal"

        db_stat = src_db.stat()
        wal_sig = (src_wal.stat().st_mtime_ns, src_wal.stat().st_size) if src_wal.is_file() else (0, 0)
        sig = (str(src_db), db_stat.st_mtime_ns, db_stat.st_size, wal_sig[0], wal_sig[1])

        if self._cached_sig != sig or not self._snapshot_db.is_file():
            dst_wal = self._tmp_dir / "zotero.sqlite-wal"
            dst_shm = self._tmp_dir / "zotero.sqlite-shm"
            for f in (dst_wal, dst_shm):
                if f.exists():
                    try:
                        f.unlink()
                    except OSError:
                        pass
            shutil.copy2(src_db, self._snapshot_db)
            if src_wal.is_file() and wal_sig[1] > 0:
                shutil.copy2(src_wal, dst_wal)
            self._cached_sig = sig

        return self._snapshot_db

    def connect(self) -> sqlite3.Connection:
        snap = self._ensure_snapshot()
        conn = sqlite3.connect(str(snap))
        conn.row_factory = sqlite3.Row
        return conn

    def resolve_attachment_path(self, att_key: str, link_mode: int | None, raw_path: str | None) -> Path | None:
        data_dir = self.data_dir
        storage_folder = data_dir / "storage" / att_key

        if raw_path:
            if raw_path.startswith("storage:"):
                rel_name = raw_path[len("storage:") :]
                candidate = storage_folder / rel_name
                if candidate.is_file():
                    return candidate
            elif raw_path.startswith("attachments:"):
                rel_name = raw_path[len("attachments:") :].lstrip("/\\")
                base = self._config.get("baseAttachmentPath")
                if base:
                    candidate = Path(base) / rel_name
                    if candidate.is_file():
                        return candidate
            else:
                p = Path(raw_path)
                if p.is_file():
                    return p

        # Fallback: scan storage/<key>/ for non-hidden document files
        if storage_folder.is_dir():
            files = [f for f in storage_folder.iterdir() if f.is_file() and not f.name.startswith(".")]
            pdfs = [f for f in files if f.suffix.lower() == ".pdf"]
            if pdfs:
                return pdfs[0]
            if files:
                return files[0]
        return None

    def get_ft_cache_path(self, att_key: str) -> Path | None:
        ft = self.data_dir / "storage" / att_key / ".zotero-ft-cache"
        return ft if ft.is_file() else None
