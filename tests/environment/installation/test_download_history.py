"""Tests for persistent download history."""

import json

import pytest

from starfleet.environment.installation.download_history import (
    load_download_history,
    save_download_record,
)
from starfleet.environment.installation.downloads import DownloadRecord


def create_record() -> DownloadRecord:
    return DownloadRecord(
        component_id="example",
        status="downloaded",
        source_host="packages.example.com",
        filename="example.bin",
        path="D:/Starfleet/packages/example.bin",
        sha256="a" * 64,
        size_bytes=1024,
        message="Package downloaded and integrity verified.",
    )


def test_missing_history_returns_empty_tuple(tmp_path) -> None:
    assert load_download_history(tmp_path / "history.json") == ()


def test_record_can_be_saved_and_loaded(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record()

    save_download_record(record, path)

    assert load_download_history(path) == (record,)


def test_multiple_records_are_preserved(tmp_path) -> None:
    path = tmp_path / "history.json"
    first = create_record()
    second = DownloadRecord(
        component_id="another",
        status="downloaded",
        source_host="downloads.example.com",
        filename="another.bin",
        path="D:/Starfleet/packages/another.bin",
        sha256="b" * 64,
        size_bytes=2048,
        message="Package downloaded and integrity verified.",
    )

    save_download_record(first, path)
    save_download_record(second, path)

    assert load_download_history(path) == (first, second)


def test_invalid_history_format_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    path.write_text('{"not": "a list"}', encoding="utf-8")

    with pytest.raises(ValueError, match="JSON list"):
        load_download_history(path)


def test_download_history_does_not_store_full_url(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record()

    save_download_record(record, path)

    stored = json.loads(path.read_text(encoding="utf-8"))

    assert "source_host" in stored[0]
    assert "url" not in stored[0]
