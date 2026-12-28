"""One offline cutover per warehouse directory. File handles release on process exit."""
import ctypes
import hashlib
from contextvars import ContextVar
import json
import os
import stat
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

if os.name == "nt":
    import _winapi

TERMINAL = {"COMMITTED", "ROLLED_BACK"}


def checked_path(path):
    path = Path(path).absolute()
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Links and reparse points are not work paths")
        if part == path and info.st_nlink > 1 and not part.is_dir():
            raise ValueError("Multiple file names for database")
    if os.name == "nt" and (path.drive.startswith("\\\\") or any(
            ":" in p or p.endswith((" ", ".")) for p in path.parts[1:] if p != "..")):
        raise ValueError("Expected canonical local path")
    return path.resolve()


def journal(directory):
    return checked_path(directory / ".gfi-switch.json")


_lease = ContextVar("warehouse_maintenance", default=None)
FORWARD = ("PREPARED", "BACKUP_VERIFIED", "OLD_DATABASE_PRESERVED", "SWAP_STARTED",
           "NEW_DATABASE_INSTALLED", "NEW_DATABASE_VERIFIED", "COMMITTED")


def marker(directory):
    return checked_path(directory / ".gfi-published")


def witness(directory):
    return checked_path(directory / ".gfi-verified")


def seal(entry):
    raw = {k: v for k, v in entry.items() if k != "checksum"}
    return hashlib.sha256(json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_steps(history):
    prev = None
    for step in history:
        if prev is None:
            allowed = {"PREPARED"}
        elif prev in TERMINAL:
            return False
        elif prev in ("ROLLBACK_STARTED", "RECOVERY_REQUIRED"):
            allowed = {"ROLLBACK_STARTED", "RECOVERY_REQUIRED"}
            if prev == "ROLLBACK_STARTED":
                allowed.add("ROLLED_BACK")
        else:
            allowed = {FORWARD[FORWARD.index(prev)+1], "ROLLBACK_STARTED", "RECOVERY_REQUIRED"}
        if step not in allowed:
            return False
        prev = step
    return bool(history)


def state(directory):
    log, anchor = journal(directory), marker(directory)
    if not log.exists() and not anchor.exists():
        if witness(directory).exists():
            return {"state": "RECOVERY_REQUIRED", "invalid": True}
        return None  # Unpublished scratch directory only.
    try:
        entry = json.loads(log.read_text(encoding="utf8"))
        if (entry["checksum"] != seal(entry) or not valid_steps(entry["history"])
                or entry["state"] != entry["history"][-1]
                or entry["target"] != anchor.read_text(encoding="utf8")
                or Path(entry["target"]).name != entry["target"]):
            raise ValueError("Invalid journal")
        if entry["state"] in TERMINAL:
            if witness(directory).read_text(encoding="ascii") != entry["checksum"]:
                raise ValueError("Missing terminal verification")
            expected = entry["new" if entry["state"] == "COMMITTED" else "old"]
            path = checked_path(directory / entry["target"])
            if Path(str(path)+".wal").exists():
                raise ValueError("Pending WAL")
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected["sha256"]:
                    raise ValueError("Terminal database mismatch")
        return entry
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {"state": "RECOVERY_REQUIRED", "invalid": True}


def require_ready(directory):
    entry = state(directory)
    if not entry or entry["state"] not in TERMINAL:
        raise RuntimeError("RECOVERY_REQUIRED: no verified release")
    return entry


@contextmanager
def gate(directory, *, exclusive=False, recovering=False):
    lock = checked_path(directory / ".gfi-maintenance.lock")
    if os.name == "nt":
        handle = _winapi.CreateFile(str(lock), 0x80000000, 0 if exclusive else 1, 0, 4, 128, 0)
    else:
        import fcntl
        handle = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name != "nt":
            fcntl.flock(handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        if not recovering:
            entry = state(directory)
            if entry is not None and entry.get("state") not in TERMINAL:
                raise RuntimeError("Pending cutover: recovery required")
        token = _lease.set(directory if exclusive else None)
        try:
            yield
        finally:
            _lease.reset(token)
    finally:
        if os.name == "nt":
            _winapi.CloseHandle(handle)
        else:
            os.close(handle)


@contextmanager
def freeze(path, *, allow_rename=True):
    # Share READ and, only for switchable files, DELETE. The handle follows
    # the file object across an atomic rename and excludes raw DuckDB writers.
    if os.name != "nt":
        raise RuntimeError("Cutover requires Windows file sharing enforcement")
    handle = _winapi.CreateFile(str(path), 0x80000000, 5 if allow_rename else 1, 0, 3, 128, 0)
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


def install(source, target):
    """Windows FileRenameInfoEx with REPLACE_IF_EXISTS | POSIX_SEMANTICS."""
    if _lease.get() is None or Path(source).parent != _lease.get() or Path(target).parent != _lease.get():
        raise PermissionError("Exclusive publication lease required")
    from .publisher import check_scope
    check_scope(_lease.get())
    encoded = str(target).encode("utf-16le")

    class RenameInfo(ctypes.Structure):
        _fields_ = [("flags", wintypes.DWORD), ("root", wintypes.HANDLE),
                    ("length", wintypes.DWORD), ("name", ctypes.c_char * (len(encoded) + 2))]

    info = RenameInfo(3, None, len(encoded))
    ctypes.memmove(ctypes.addressof(info) + RenameInfo.name.offset, encoded, len(encoded))
    handle = _winapi.CreateFile(str(source), 0x10000, 5, 0, 3, 128, 0)
    try:
        if not ctypes.windll.kernel32.SetFileInformationByHandle(
                wintypes.HANDLE(handle), 22, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError()
    finally:
        _winapi.CloseHandle(handle)
