"""Tests for storage capacity assessment."""

import shutil

import pytest

from starfleet.environment.storage.assessment import (
    assess_storage,
    format_bytes,
)


def mock_disk_usage(total: int, used: int, free: int):
    """Create a disk usage result matching shutil.disk_usage()."""

    return shutil._ntuple_diskusage(total, used, free)


def test_storage_assessment_with_sufficient_space(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: mock_disk_usage(1000, 200, 800),
    )

    result = assess_storage(
        target_path=tmp_path / "new_directory",
        required_bytes=500,
        safety_reserve_bytes=100,
    )

    assert result.sufficient_space is True
    assert result.free_bytes == 800
    assert result.required_bytes == 500
    assert result.safety_reserve_bytes == 100


def test_storage_assessment_with_insufficient_space(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: mock_disk_usage(1000, 800, 200),
    )

    result = assess_storage(
        target_path=tmp_path,
        required_bytes=500,
        safety_reserve_bytes=100,
    )

    assert result.sufficient_space is False
    assert "Insufficient space" in result.message


def test_assessment_uses_nearest_existing_parent(
    tmp_path,
    monkeypatch,
) -> None:
    existing = tmp_path / "existing"
    existing.mkdir()

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: mock_disk_usage(1000, 200, 800),
    )

    result = assess_storage(
        target_path=existing / "future" / "database",
        required_bytes=100,
        safety_reserve_bytes=100,
    )

    assert result.existing_path == str(existing.resolve())


@pytest.mark.parametrize(
    "required_bytes,reserve",
    [
        (-1, 0),
        (0, -1),
    ],
)
def test_negative_storage_requirements_are_rejected(
    tmp_path,
    required_bytes: int,
    reserve: int,
) -> None:
    with pytest.raises(ValueError):
        assess_storage(
            target_path=tmp_path,
            required_bytes=required_bytes,
            safety_reserve_bytes=reserve,
        )


@pytest.mark.parametrize(
    "value,expected",
    [
        (0, "0.00 B"),
        (1024, "1.00 KiB"),
        (1024**2, "1.00 MiB"),
        (1024**3, "1.00 GiB"),
    ],
)
def test_format_bytes(value: int, expected: str) -> None:
    assert format_bytes(value) == expected


def test_format_bytes_rejects_negative_values() -> None:
    with pytest.raises(ValueError):
        format_bytes(-1)
