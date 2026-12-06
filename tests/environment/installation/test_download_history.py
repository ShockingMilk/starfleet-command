"""Tests for persistent download history."""

import json

import pytest

from starfleet.environment.installation.download_history import (
    DOWNLOAD_HISTORY_SCHEMA_VERSION,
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
    path.write_text('{"not": "a history document"}', encoding="utf-8")

    with pytest.raises(ValueError, match="schema version"):
        load_download_history(path)


def test_download_history_does_not_store_full_url(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record()

    save_download_record(record, path)

    stored = json.loads(path.read_text(encoding="utf-8"))

    assert stored["schema_version"] == DOWNLOAD_HISTORY_SCHEMA_VERSION
    assert "source_host" in stored["records"][0]
    assert "url" not in stored["records"][0]


def test_legacy_list_format_remains_readable(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record()

    path.write_text(
        json.dumps([record.__dict__]),
        encoding="utf-8",
    )

    assert load_download_history(path) == (record,)


def test_unsupported_history_schema_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 999,
                "records": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unsupported"):
        load_download_history(path)


def test_unknown_record_fields_are_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record().__dict__ | {"unexpected": "value"}

    path.write_text(
        json.dumps(
            {
                "schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION,
                "records": [record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unknown download history fields"):
        load_download_history(path)


def test_invalid_sha256_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record().__dict__ | {"sha256": "not-a-hash"}

    path.write_text(
        json.dumps(
            {
                "schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION,
                "records": [record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="sha256"):
        load_download_history(path)


def test_negative_download_size_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record().__dict__ | {"size_bytes": -1}

    path.write_text(
        json.dumps(
            {
                "schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION,
                "records": [record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="size_bytes"):
        load_download_history(path)


def test_failed_download_record_can_have_no_package_path(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = DownloadRecord(
        component_id="example",
        status="failed",
        source_host="packages.example.com",
        filename="example.bin",
        path=None,
        sha256=None,
        size_bytes=0,
        message="Download failed.",
    )

    save_download_record(record, path)

    assert load_download_history(path) == (record,)


def test_save_rejects_invalid_record(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record().__class__(
        component_id="example",
        status="unknown",
        source_host="packages.example.com",
        filename="example.bin",
        path="D:/Starfleet/packages/example.bin",
        sha256="a" * 64,
        size_bytes=1024,
        message="Invalid status.",
    )

    with pytest.raises(ValueError, match="Download status"):
        save_download_record(record, path)

def test_boolean_schema_version_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": True,
                "records": [],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unsupported"):
        load_download_history(path)


def test_missing_records_field_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    path.write_text(
        json.dumps({"schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Missing"):
        load_download_history(path)


def test_failed_record_with_only_path_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"

    record = DownloadRecord(
        component_id="example",
        status="failed",
        source_host="packages.example.com",
        filename="example.bin",
        path="D:/Starfleet/packages/example.bin",
        sha256=None,
        size_bytes=0,
        message="Download failed.",
    )

    with pytest.raises(ValueError, match="both path and checksum"):
        save_download_record(record, path)


def test_failed_record_with_only_checksum_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"

    record = DownloadRecord(
        component_id="example",
        status="failed",
        source_host="packages.example.com",
        filename="example.bin",
        path=None,
        sha256="a" * 64,
        size_bytes=0,
        message="Download failed.",
    )

    with pytest.raises(ValueError, match="both path and checksum"):
        save_download_record(record, path)


def test_history_symlink_is_rejected(tmp_path) -> None:
    target = tmp_path / "target.json"
    target.write_text("[]", encoding="utf-8")

    link = tmp_path / "history.json"

    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are unavailable in this environment.")

    with pytest.raises(ValueError, match="symbolic link"):
        load_download_history(link)


def test_history_unknown_top_level_fields_are_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION,
                "records": [],
                "unexpected": True,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Unknown download history fields"):
        load_download_history(path)


def test_non_string_download_status_is_rejected(tmp_path) -> None:
    path = tmp_path / "history.json"
    record = create_record().__dict__ | {"status": []}

    path.write_text(
        json.dumps(
            {
                "schema_version": DOWNLOAD_HISTORY_SCHEMA_VERSION,
                "records": [record],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Download status"):
        load_download_history(path)
