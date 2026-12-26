"""Consistent backup of the state database and durable assets, validated in isolation (C16).

A snapshot is a directory with ``state.db`` (SQLite's own backup API, so it is
consistent while the database is in use), every regular file under the store's
``assets`` folder, ``record.db`` if there is one, and ``manifest.json`` holding
digests, sizes and the schema version. Validation reads only the archive and never writes anywhere. Restoring
requires an explicit ``apply`` into a clean target directory, never deletes the
prior installation, and leaves the restored copy inactive until ``activate``
so that no restored row can touch the live library by accident. Synthetic
files only; no media or network.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import pathlib
import posixpath
import shutil
import sqlite3
import tempfile

from .migrations import MIGRATIONS
from .private import give
from .store import StoreError

FORMAT = 1
DATABASE = "state.db"
MANIFEST = "manifest.json"
ASSETS = "assets"
RECORD = "record.db"
INACTIVE = "RESTORE_PENDING"


def digest_bytes(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def digest_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _fsync_file(path):
    with open(path, "rb+") as handle:
        os.fsync(handle.fileno())


def _fsync_dir(path):
    try:
        descriptor = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        try:
            os.fsync(descriptor)
        except OSError:
            pass
    finally:
        os.close(descriptor)


def _fsync_tree(folder):
    """Flush every directory in a tree and the tree itself, children first."""
    folder = pathlib.Path(folder)
    for root, directories, _files in os.walk(folder, topdown=False):
        base = pathlib.Path(root)
        for name in directories:
            _fsync_dir(base / name)
        _fsync_dir(base)


def _copy_database(store, database_path):
    copy = sqlite3.connect(database_path)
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
    return schema, tables


def _copy_record(source, target):
    """The record of the login and of sharing. The login itself (``access.db``) stays out of every backup."""
    if source.is_symlink() or not source.is_file():
        return None
    os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        found = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
        copy = sqlite3.connect(target)
        try:
            found.backup(copy)
            if _integrity(copy) != "ok":
                raise StoreError("the record of the login is damaged")
        finally:
            copy.close()
            found.close()
    except sqlite3.Error as error:
        raise StoreError("the record of the login cannot be read") from error
    _fsync_file(target)
    return {"sha256": digest_file(target), "bytes": target.stat().st_size}


def _record_problem(archive, entry):
    path = archive / RECORD
    if entry is None:
        return "record_unlisted" if path.exists() or path.is_symlink() else None
    if not isinstance(entry, dict) or path.is_symlink() or not path.is_file():
        return "record_entry"
    if path.stat().st_size != entry.get("bytes") or digest_file(path) != entry.get("sha256"):
        return "record_digest"
    return None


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


def _walk_assets(folder):
    """Regular files and symbolic links under an assets folder, relative POSIX paths."""
    files, links = [], []
    if not folder.is_dir():
        return files, links
    for root, directories, names in os.walk(folder, followlinks=False):
        base = pathlib.Path(root)
        for name in directories:
            path = base / name
            if path.is_symlink():
                links.append(path.relative_to(folder).as_posix())
        for name in names:
            path = base / name
            if path.is_symlink():
                links.append(path.relative_to(folder).as_posix())
            elif path.is_file():
                files.append(path)
    return sorted(files), sorted(links)


def _is_store_folder(path):
    database = path / DATABASE
    if not database.is_file() or not (path / ASSETS).is_dir():
        return False
    try:
        connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            names = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
        finally:
            connection.close()
    except (sqlite3.Error, ValueError):
        return False
    return {"item", "word", "delivery"} <= names


def _inside(child, parent):
    child = pathlib.Path(child).resolve()
    parent = pathlib.Path(parent).resolve()
    return child == parent or parent in child.parents


def inactive(store):
    """True when this folder is a restored copy that has not been activated."""
    return (pathlib.Path(store.folder) / INACTIVE).exists()


def activate(store_or_folder):
    """Explicitly make a restored copy active by removing its restore marker."""
    folder = pathlib.Path(getattr(store_or_folder, "folder", store_or_folder))
    marker = folder / INACTIVE
    if not marker.is_file():
        raise StoreError("this copy is not a restored copy waiting for activation")
    marker.unlink()
    _fsync_dir(folder)
    return True


def _new(folder):
    """Makes a folder. Returns the outermost one that was not there, and the owner that all of it should have."""
    new = folder
    while not new.exists() and not new.parent.exists():
        new = new.parent
    owner = (new if new.exists() else new.parent).stat()
    folder.mkdir(parents=True, exist_ok=True)
    return new, owner


def snapshot(store, destination, now=None):
    """Write a consistent snapshot of the store into a new or empty directory."""
    target = pathlib.Path(destination)
    if _inside(target, store.folder):
        raise StoreError("the snapshot destination must be outside the store folder")
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise StoreError("the snapshot destination must be a new or empty directory")
    source_assets = pathlib.Path(store.folder) / ASSETS
    _files, links = _walk_assets(source_assets)
    if links:
        raise StoreError("the assets folder contains a symbolic link, which is not backed up")
    new, owner = _new(target)
    schema, tables = _copy_database(store, target / DATABASE)
    _fsync_file(target / DATABASE)

    # List the assets after the database copy: anything added to the store while the
    # database was being copied is included, which cannot leave a row without its file.
    files, links = _walk_assets(source_assets)
    if links:
        raise StoreError("a symbolic link appeared in the assets folder during the snapshot")
    assets = []
    for path in files:
        relative = path.relative_to(source_assets).as_posix()
        copy_to = target / ASSETS / relative
        copy_to.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(path, copy_to)
        except FileNotFoundError as error:
            raise StoreError(f"an asset disappeared during snapshot: {relative}") from error
        _fsync_file(copy_to)
        _fsync_dir(copy_to.parent)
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
    if record := _copy_record(pathlib.Path(store.folder) / RECORD, target / RECORD):
        manifest["record"] = record
    temporary = target / (MANIFEST + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, target / MANIFEST)
    give(new, owner)  # or a container that runs as root would keep it for itself
    _fsync_tree(target / ASSETS)
    _fsync_tree(target)
    _fsync_dir(target.parent)
    return manifest


def _number(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate(archive):
    """Check an archive without writing anything; report problems and missing assets."""
    report, _manifest = _validate(archive)
    return report


def _validate(archive):
    """Return the report and the one parsed manifest that was checked."""
    archive = pathlib.Path(archive)
    report = {"ok": False, "problems": [], "missing": [], "schema": None, "compatible": False}
    manifest_path = archive / MANIFEST
    if manifest_path.is_symlink() or not manifest_path.is_file():
        report["problems"].append("manifest_missing")
        return report, None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report["problems"].append("manifest_unreadable")
        return report, None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        report["problems"].append("manifest_format")
        return report, None
    database = manifest.get("database")
    if not isinstance(database, dict) or database.get("file") != DATABASE:
        report["problems"].append("database_entry")
        return report, None
    db_path = archive / DATABASE
    if db_path.is_symlink() or not db_path.is_file():
        report["missing"].append(DATABASE)
        return report, manifest
    try:
        if digest_file(db_path) != database.get("sha256"):
            report["problems"].append("database_digest")
        if db_path.stat().st_size != database.get("bytes"):
            report["problems"].append("database_size")
        uri = db_path.resolve().as_uri() + "?mode=ro"
        copy = sqlite3.connect(uri, uri=True)
        try:
            if _integrity(copy) != "ok":
                report["problems"].append("database_integrity")
            schema = copy.execute("PRAGMA user_version").fetchone()[0]
            tables = _tables(copy)
        finally:
            copy.close()
    except (sqlite3.Error, ValueError):
        report["problems"].append("database_unreadable")
        return report, manifest
    report["schema"] = schema
    if schema != database.get("schema") or tables != database.get("tables"):
        report["problems"].append("manifest_mismatch")
    if schema > len(MIGRATIONS):
        report["problems"].append("schema_newer")

    if problem := _record_problem(archive, manifest.get("record")):
        report["problems"].append(problem)

    assets = manifest.get("assets")
    if not isinstance(assets, list):
        report["problems"].append("assets_entry")
        return report, manifest
    seen = set()
    listed = set()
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
            or posixpath.normpath(relative) != relative
        ):
            report["problems"].append("asset_path")
            continue
        if relative in seen:
            report["problems"].append(f"asset_duplicate:{relative}")
            continue
        seen.add(relative)
        listed.add(relative)
        path = archive / ASSETS / relative
        if path.is_symlink() or not path.is_file():
            report["missing"].append(relative)
            continue
        if not _number(entry.get("bytes")) or path.stat().st_size != entry.get("bytes"):
            report["problems"].append(f"asset_size:{relative}")
        if digest_file(path) != entry.get("sha256"):
            report["problems"].append(f"asset_digest:{relative}")
    files, links = _walk_assets(archive / ASSETS)
    for link in links:
        report["problems"].append(f"asset_link:{link}")
    for path in files:
        relative = path.relative_to(archive / ASSETS).as_posix()
        if relative not in listed:
            report["problems"].append(f"asset_unlisted:{relative}")
    report["compatible"] = not report["problems"] and schema <= len(MIGRATIONS)
    report["ok"] = report["compatible"] and not report["missing"]
    return report, manifest


def apply(archive, target, *, allow_missing=False):
    """Restore a validated archive into a clean, separate directory.

    The target must not exist or must be an empty directory, must not be the
    archive or inside it, and must not sit inside a folder holding a state.db.
    Files are verified again while copying; a missing or changed file fails the
    restore and leaves no target behind. Missing assets must be accepted
    explicitly with ``allow_missing=True``. The result stays inactive until
    ``activate`` is called.
    """
    archive = pathlib.Path(archive)
    target = pathlib.Path(target)
    if target.exists():
        if not target.is_dir() or any(target.iterdir()):
            raise StoreError("the restore target must be a new or empty directory")
    if _inside(target, archive):
        raise StoreError("the restore target must be separate from the archive")
    for parent in (target.resolve(), *target.resolve().parents):
        if _is_store_folder(parent):
            raise StoreError("the restore target must not sit inside an active store")
    report, manifest = _validate(archive)
    blocked = report["problems"] or (report["missing"] and not allow_missing)
    if blocked or not report["compatible"] or manifest is None:
        details = report["problems"] or [f"missing:{name}" for name in report["missing"]]
        raise StoreError("the archive cannot be restored: " + ", ".join(details))

    missing = set(report["missing"])
    kept = target.exists()
    new, owner = _new(target)  # taken away again below, but the folders around it stay
    work = pathlib.Path(tempfile.mkdtemp(prefix=".captionarr-restore-", dir=target.parent))
    try:
        (work / ASSETS).mkdir()
        shutil.copyfile(archive / DATABASE, work / DATABASE)
        _fsync_file(work / DATABASE)
        if digest_file(work / DATABASE) != manifest["database"]["sha256"]:
            raise StoreError("the restored database copy does not match the manifest")
        if manifest.get("record"):
            os.close(os.open(work / RECORD, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            shutil.copyfile(archive / RECORD, work / RECORD)
            _fsync_file(work / RECORD)
            if digest_file(work / RECORD) != manifest["record"]["sha256"]:
                raise StoreError("the restored record does not match the manifest")
        restored_assets = []
        omitted = []
        for entry in manifest["assets"]:
            relative = entry["path"]
            source = archive / ASSETS / relative
            if not source.is_file():
                if relative in missing:
                    omitted.append(relative)
                    continue
                raise StoreError(f"asset disappeared during restore: {relative}")
            copy_to = work / ASSETS / relative
            copy_to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy_to)
            _fsync_file(copy_to)
            _fsync_dir(copy_to.parent)
            if digest_file(copy_to) != entry["sha256"]:
                raise StoreError(f"a restored asset does not match the manifest: {relative}")
            restored_assets.append(relative)
        marker = work / INACTIVE
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write("restored copy; call backup.activate before use\n")
            handle.flush()
            os.fsync(handle.fileno())
        _fsync_tree(work / ASSETS)
        _fsync_tree(work)
        give(work, owner)
        target.rmdir()
        os.replace(work, target)
        if not kept:
            give(new, owner)
        _fsync_dir(target.parent)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        if not kept:
            with contextlib.suppress(OSError):
                target.rmdir()
        raise
    return {
        "target": str(target),
        "schema": manifest["database"]["schema"],
        "assets": restored_assets,
        "missing": omitted,
        "administrator": "not in the backup: the web interface has to be set up again, and sharing is off",
    }
