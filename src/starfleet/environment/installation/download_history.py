"""Persistent, validated history of installation package downloads."""

import json
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any

from starfleet.environment.installation.downloads import DownloadRecord

DOWNLOAD_HISTORY_SCHEMA_VERSION = 1

_RECORD_FIELDS = {
    "component_id",
    "status",
    "source_host",
    "filename",
    "path",
    "sha256",
    "size_bytes",
    "message",
}


def _validate_sha256(value: object) -> None:
    """Validate a canonical SHA-256 hexadecimal value."""

    if not isinstance(value, str) or len(value) != 64:
        raise ValueError(
            "sha256 must contain exactly 64 hexadecimal characters."
        )

    if any(character not in "0123456789abcdefABCDEF" for character in value):
        raise ValueError("sha256 must be hexadecimal.")


def _validate_download_record(record: DownloadRecord) -> None:
    """Validate a download record before loading or saving it."""

    if not isinstance(record, DownloadRecord):
        raise ValueError("Each history entry must be a DownloadRecord.")

    for field_name in (
        "component_id",
        "source_host",
        "filename",
        "message",
    ):
        value = getattr(record, field_name)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must be a non-empty string.")

    if (
        not isinstance(record.status, str)
        or record.status not in {"downloaded", "failed"}
    ):
        raise ValueError("Download status must be 'downloaded' or 'failed'.")

    if record.path is not None:
        if not isinstance(record.path, str) or not record.path.strip():
            raise ValueError("path must be a non-empty string or None.")

    if record.sha256 is not None:
        _validate_sha256(record.sha256)

    if (
        isinstance(record.size_bytes, bool)
        or not isinstance(record.size_bytes, int)
        or record.size_bytes < 0
    ):
        raise ValueError("size_bytes must be a non-negative integer.")

    if record.status == "downloaded":
        if record.path is None:
            raise ValueError(
                "A downloaded record must include its package path."
            )

        if record.sha256 is None:
            raise ValueError(
                "A downloaded record must include its SHA-256 hash."
            )

    elif (record.path is None) != (record.sha256 is None):
        raise ValueError(
            "A failed record must either include both path and checksum "
            "or neither."
        )


def _record_from_dict(item: dict[str, Any]) -> DownloadRecord:
    """Build and validate a download record from JSON data."""

    if not isinstance(item, dict):
        raise ValueError("Each download history entry must be an object.")

    unknown_fields = set(item) - _RECORD_FIELDS
    missing_fields = _RECORD_FIELDS - set(item)

    if unknown_fields:
        raise ValueError(
            f"Unknown download history fields: {sorted(unknown_fields)}"
        )

    if missing_fields:
        raise ValueError(
            f"Missing download history fields: {sorted(missing_fields)}"
        )

    try:
        record = DownloadRecord(**item)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"Invalid download history record: {error}"
        ) from error

    _validate_download_record(record)
    return record


def _reject_unsafe_history_path(path: Path) -> None:
    """Reject history paths that are links or non-regular files."""

    try:
        file_info = path.lstat()
    except FileNotFoundError:
        return

    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attributes = getattr(file_info, "st_file_attributes", 0)

    if stat.S_ISLNK(file_info.st_mode) or attributes & reparse_flag:
        raise ValueError(
            "Download history must not be a symbolic link or reparse point."
        )

    if not stat.S_ISREG(file_info.st_mode):
        raise ValueError("Download history path is not a regular file.")


def _read_history_data(path: Path) -> tuple[DownloadRecord, ...]:
    """Read and validate history without acquiring the writer lock."""

    _reject_unsafe_history_path(path)

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(
            f"Unable to read download history: {error}"
        ) from error

    # Legacy format: a bare JSON list.
    if isinstance(data, list):
        raw_records = data

    elif isinstance(data, dict):
        schema_version = data.get("schema_version")

        if (
            isinstance(schema_version, bool)
            or not isinstance(schema_version, int)
            or schema_version != DOWNLOAD_HISTORY_SCHEMA_VERSION
        ):
            raise ValueError(
                "Unsupported download history schema version: "
                f"{schema_version!r}"
            )

        unknown_fields = set(data) - {"schema_version", "records"}
        missing_fields = {"schema_version", "records"} - set(data)

        if unknown_fields:
            raise ValueError(
                f"Unknown download history fields: {sorted(unknown_fields)}"
            )

        if missing_fields:
            raise ValueError(
                f"Missing download history fields: {sorted(missing_fields)}"
            )

        raw_records = data["records"]

        if not isinstance(raw_records, list):
            raise ValueError("Download history records must be a JSON list.")

    else:
        raise ValueError(
            "Download history must contain a JSON list or versioned object."
        )

    records: list[DownloadRecord] = []

    for item in raw_records:
        records.append(_record_from_dict(item))

    return tuple(records)


@contextmanager
def _history_file_lock(path: Path) -> Iterator[None]:
    """Serialize history writers across processes on Windows and POSIX."""

    lock_path = path.with_name(f"{path.name}.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)

    _reject_unsafe_history_path(lock_path)

    with lock_path.open("a+b") as lock_file:
        lock_info = os.fstat(lock_file.fileno())

        if not stat.S_ISREG(lock_info.st_mode):
            raise ValueError("Download history lock is not a regular file.")

        lock_file.seek(0, os.SEEK_END)

        if lock_file.tell() == 0:
            lock_file.write(b"\0")
            lock_file.flush()

        lock_file.seek(0)

        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)

            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)

        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)

            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def load_download_history(path: Path) -> tuple[DownloadRecord, ...]:
    """Load and validate previously recorded package downloads."""

    if not isinstance(path, Path):
        raise TypeError("Download history path must be a pathlib.Path.")

    return _read_history_data(path.expanduser())


def _write_history(
    path: Path,
    records: tuple[DownloadRecord, ...],
) -> None:
    """Atomically write the versioned history document."""

    path.parent.mkdir(parents=True, exist_ok=True)

    document = {
        "schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION,
        "records": [asdict(record) for record in records],
    }

    temporary_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            json.dump(
                document,
                temporary_file,
                indent=2,
                ensure_ascii=False,
            )
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temporary_path, path)
        temporary_path = None

        if os.name != "nt":
            try:
                directory_fd = os.open(
                    path.parent,
                    getattr(os, "O_DIRECTORY", 0) | os.O_RDONLY,
                )
            except OSError:
                return

            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)

    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def save_download_record(
    record: DownloadRecord,
    path: Path,
) -> None:
    """Append a validated record without losing concurrent writer updates."""

    if not isinstance(path, Path):
        raise TypeError("Download history path must be a pathlib.Path.")

    path = path.expanduser()
    _validate_download_record(record)

    with _history_file_lock(path):
        existing_records = _read_history_data(path)
        updated_records = (*existing_records, record)
        _write_history(path, updated_records)
