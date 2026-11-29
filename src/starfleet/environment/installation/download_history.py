"""Persistent history of installation package downloads."""

import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path

from starfleet.environment.installation.downloads import DownloadRecord


def load_download_history(path: Path) -> tuple[DownloadRecord, ...]:
    """Load previously recorded package downloads."""

    path = Path(path)

    if not path.exists():
        return ()

    with path.open("r", encoding="utf-8") as history_file:
        entries = json.load(history_file)

    if not isinstance(entries, list):
        raise ValueError("Download history must contain a JSON list.")

    return tuple(DownloadRecord(**entry) for entry in entries)


def save_download_record(
    record: DownloadRecord,
    path: Path,
) -> None:
    """Append a download record using an atomic file replacement."""

    path = Path(path)
    existing_records = load_download_history(path)

    updated_records = [
        *existing_records,
        record,
    ]

    path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=".starfleet-history-",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            json.dump(
                [asdict(item) for item in updated_records],
                temporary_file,
                indent=2,
            )
            temporary_file.write("\n")

        os.replace(temporary_path, path)
        temporary_path = None

    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
