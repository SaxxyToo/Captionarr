"""Consistent backup of the state database and durable assets, validated in isolation (C16).

A snapshot is a directory with ``state.db`` (SQLite's own backup API, so it is
consistent while the database is in use), every regular file under the store's
``assets`` folder, and ``manifest.json`` holding digests, sizes and the schema
version. Validation reads only the archive and never touches the active state.
Restoring requires an explicit ``apply`` into a clean target directory and
never deletes the prior installation. Synthetic files only; no media or network.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
import tempfile

from .migrations import MIGRATIONS
from .store import StoreError

FORMAT = 1
DATABASE = "state.db"
MANIFEST = "manifest.json"
ASSETS = "assets"


def digest_bytes(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def digest_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _tables(db):
    return sorted(
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        )
    )


def _integrity(db):
    row = db.execute("PRAGMA integrity_check").fetchone()
    return row[0] if row else "unknown"


def snapshot(store, destination, now=None):
    """Write a consistent snapshot of the store into a new or empty directory."""
    target = pathlib.Path(destination)
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise StoreError("the snapshot destination must be a new or empty directory")
    target.mkdir(parents=True, exist_ok=True)
    copy = sqlite3.connect(target / DATABASE)
    try:
        store.db.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")
        copy.commit()
        if _integrity(copy) != "ok":
            raise StoreError("the database copy failed its integrity check")
        schema = copy.execute("PRAGMA user_version").fetchone()[0]
        tables = _tables(copy)
    finally:
        copy.close()

    assets = []
    folder = pathlib.Path(store.folder) / ASSETS
    if folder.is_dir():
        for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
            relative = path.relative_to(folder).as_posix()
            copy_to = target / ASSETS / relative
            copy_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy_to)
            assets.append(
                {
                    "path": relative,
                    "sha256": digest_file(copy_to),
                    "bytes": copy_to.stat().st_size,
                }
            )
    database_path = target / DATABASE
    manifest = {
        "format": FORMAT,
        "created": now,
        "database": {
            "file": DATABASE,
            "sha256": digest_file(database_path),
            "bytes": database_path.stat().st_size,
            "schema": schema,
            "tables": tables,
        },
        "assets": assets,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                   encoding="utf-8")
    return manifest


def validate(archive):
    """Check an archive without writing anything; report problems and missing assets."""
    archive = pathlib.Path(archive)
    report = {"ok": False, "problems": [], "missing": [], "schema": None, "compatible": False}
    manifest_path = archive / MANIFEST
    if not manifest_path.is_file():
        report["problems"].append("manifest_missing")
        return report
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report["problems"].append("manifest_unreadable")
        return report
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        report["problems"].append("manifest_format")
        return report
    database = manifest.get("database")
    if not isinstance(database, dict) or database.get("file") != DATABASE:
        report["problems"].append("database_entry")
        return report
    db_path = archive / DATABASE
    if not db_path.is_file() or db_path.is_symlink():
        report["missing"].append(DATABASE)
        return report
    try:
        if digest_file(db_path) != database.get("sha256"):
            report["problems"].append("database_digest")
        copy = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            if _integrity(copy) != "ok":
                report["problems"].append("database_integrity")
            schema = copy.execute("PRAGMA user_version").fetchone()[0]
            tables = _tables(copy)
        finally:
            copy.close()
    except sqlite3.Error:
        report["problems"].append("database_unreadable")
        return report
    report["schema"] = schema
    if schema != database.get("schema") or tables != database.get("tables"):
        report["problems"].append("manifest_mismatch")
    if schema > len(MIGRATIONS):
        report["problems"].append("schema_newer")
    report["compatible"] = not report["problems"] and schema <= len(MIGRATIONS)

    assets = manifest.get("assets")
    if not isinstance(assets, list):
        report["problems"].append("assets_entry")
        return report
    for entry in assets:
        if not isinstance(entry, dict):
            report["problems"].append("asset_entry")
            continue
        relative = entry.get("path")
        if (
            not isinstance(relative, str)
            or not relative
            or pathlib.PurePosixPath(relative).is_absolute()
            or ".." in pathlib.PurePosixPath(relative).parts
        ):
            report["problems"].append("asset_path")
            continue
        path = archive / ASSETS / relative
        if path.is_symlink() or not path.is_file():
            report["missing"].append(relative)
            continue
        if digest_file(path) != entry.get("sha256"):
            report["problems"].append(f"asset_digest:{relative}")
    report["ok"] = report["compatible"] and not report["problems"] and not report["missing"]
    return report


def apply(archive, target, *, allow_missing=False):
    """Restore a validated archive into a clean, separate directory.

    The target must not exist or must be an empty directory, and must not be the
    archive or inside it. Nothing outside the target is written or deleted.
    Missing assets must be accepted explicitly with ``allow_missing=True``.
    """
    archive = pathlib.Path(archive)
    target = pathlib.Path(target)
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise StoreError("the restore target must be a new or empty directory")
    if target.resolve() == archive.resolve() or archive.resolve() in target.resolve().parents:
        raise StoreError("the restore target must be separate from the archive")
    report = validate(archive)
    blocked = report["problems"] or report["missing"] and not allow_missing
    if blocked or not report["compatible"]:
        details = report["problems"] or [f"missing:{name}" for name in report["missing"]]
        raise StoreError("the archive cannot be restored: " + ", ".join(details))

    manifest = json.loads((archive / MANIFEST).read_text(encoding="utf-8"))
    target.parent.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix=".captionarr-restore-", dir=target.parent))
    try:
        (work / ASSETS).mkdir()
        shutil.copyfile(archive / DATABASE, work / DATABASE)
        if digest_file(work / DATABASE) != manifest["database"]["sha256"]:
            raise StoreError("the restored database copy does not match the manifest")
        restored_assets = []
        for entry in manifest["assets"]:
            source = archive / ASSETS / entry["path"]
            if not source.is_file():
                continue
            copy_to = work / ASSETS / entry["path"]
            copy_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy_to)
            if digest_file(copy_to) != entry["sha256"]:
                raise StoreError("a restored asset does not match the manifest")
            restored_assets.append(entry["path"])
        if target.exists():
            target.rmdir()
        os.replace(work, target)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return {
        "target": str(target),
        "schema": manifest["database"]["schema"],
        "assets": restored_assets,
        "missing": list(report["missing"]),
    }
