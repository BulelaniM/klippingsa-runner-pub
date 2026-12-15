"""File-safety guard for the quality loop.

Enforces the loop's allowlist, and takes/verifies/restores SHA-256 backed
snapshots of exactly the files the loop is allowed to touch.

Rules (from loop_config.json / owner directive):
  * Only paths inside the allowlist may be modified by the loop.
  * Backups live OUTSIDE the repo (temp dir), so the working tree is never
    polluted with guard artifacts.
  * Git access is read-only (status/diff only). No commit, push, reset,
    checkout, or stash is ever issued by this module.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_ALLOWLIST = (
    "tools/quality_loop/loop_config.json",
    "tools/quality_loop/loop_controller.py",
    "tools/quality_loop/metrics.py",
    "tools/quality_loop/judges.py",
    "tools/quality_loop/advisor.py",
    "tools/quality_loop/git_guard.py",
    "tests/test_quality_loop.py",
)

PROTECTED_ALWAYS = (
    "bot.py",
    "config.json",
    "config.editorial_pro_v1.json",
    "config.editorial_pro_v2.json",
)


class AllowlistViolation(RuntimeError):
    pass


class SnapshotCorrupt(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rel(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


@dataclass
class GitGuard:
    root: Path
    allowlist: tuple = DEFAULT_ALLOWLIST
    backup_dir: Path | None = None
    _extra_protected: tuple = field(default=PROTECTED_ALWAYS, repr=False)

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        if self.backup_dir is None:
            self.backup_dir = Path(tempfile.gettempdir()) / "sa_quality_loop_backup"

    # -- allowlist ----------------------------------------------------------
    def _normalized(self, path) -> str:
        p = Path(path)
        if p.is_absolute():
            try:
                return _rel(self.root, p)
            except ValueError as exc:
                raise AllowlistViolation(f"path outside repo: {path}") from exc
        return p.as_posix()

    def is_allowed(self, path) -> bool:
        rel = self._normalized(path)
        if rel in self._extra_protected:
            return False
        return rel in tuple(a.replace("\\", "/") for a in self.allowlist)

    def check_write(self, path) -> None:
        if not self.is_allowed(path):
            raise AllowlistViolation(
                f"write target not in quality-loop allowlist: {path}"
            )

    # -- snapshot / backup --------------------------------------------------
    def snapshot(self, stamp: str) -> dict:
        """Copy every allowlisted existing file to the backup dir; return manifest."""
        stamp = re.sub(r"[^A-Za-z0-9._-]", "_", stamp)
        dest = self.backup_dir / stamp
        dest.mkdir(parents=True, exist_ok=True)
        manifest = {}
        for rel in self.allowlist:
            src = self.root / rel
            if not src.is_file():
                continue
            (dest / (src.parent.name + "_" + src.name)).write_bytes(src.read_bytes())
            manifest[rel] = _sha256(src)
        (dest / "manifest.json").write_text(json.dumps(manifest, indent=2))
        return manifest

    def _load_latest(self) -> tuple[Path, dict]:
        if not self.backup_dir.is_dir():
            raise SnapshotCorrupt("no backup directory found")
        entries = sorted(
            (p for p in self.backup_dir.iterdir() if (p / "manifest.json").is_file()),
            key=lambda p: p.stat().st_mtime,
        )
        if not entries:
            raise SnapshotCorrupt("no manifest found in backup directory")
        latest = entries[-1]
        manifest = json.loads((latest / "manifest.json").read_text())
        return latest, manifest

    def verify(self) -> dict:
        """Re-hash allowlisted files against the latest manifest. Returns {rel: ok}."""
        latest, manifest = self._load_latest()
        result = {}
        for rel, expected in manifest.items():
            src = self.root / rel
            ok = src.is_file() and _sha256(src) == expected
            result[rel] = ok
        if not all(result.values()):
            raise SnapshotCorrupt(
                "modified or missing: "
                + ", ".join(rel for rel, ok in result.items() if not ok)
            )
        return result

    def restore(self) -> dict:
        """Restore every allowlisted file from the latest snapshot. Returns {rel: sha}."""
        latest, manifest = self._load_latest()
        restored = {}
        for rel, expected in manifest.items():
            src = self.root / rel
            if src.is_file() and _sha256(src) == expected:
                restored[rel] = expected
                continue
            src.parent.mkdir(parents=True, exist_ok=True)
            candidates = [p for p in latest.iterdir() if p.is_file() and p.name != "manifest.json"]
            matches = [
                p for p in candidates
                if _sha256(p) == expected and p.name.endswith(src.name)
            ]
            if not matches:
                raise SnapshotCorrupt(f"no backup copy for {rel}")
            src.write_bytes(matches[0].read_bytes())
            restored[rel] = expected
        return restored

    # -- read-only git view -------------------------------------------------
    def status(self) -> list[str]:
        """git status --porcelain, filtered to allowlisted paths (read-only)."""
        out = subprocess.run(
            ["git", "-C", str(self.root), "status", "--porcelain"],
            capture_output=True, text=True, check=True,
        ).stdout
        allowed = {a.replace("\\", "/") for a in self.allowlist}
        rows = []
        for line in out.splitlines():
            path = line[3:].strip().strip('"')
            if path in allowed:
                rows.append(line)
        return rows


__all__ = [
    "GitGuard",
    "AllowlistViolation",
    "SnapshotCorrupt",
    "DEFAULT_ALLOWLIST",
    "PROTECTED_ALWAYS",
]
