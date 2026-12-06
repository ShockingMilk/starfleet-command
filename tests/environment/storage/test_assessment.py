"""Tests for storage capacity assessment."""

import os
import shutil
from pathlib import Path

import pytest

from starfleet.environment.storage.assessment import (
    assess_storage,
    assess_storage_requirements,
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


@pytest.mark.parametrize("value", [True, False, 1.5, -1])
def test_format_bytes_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        format_bytes(value)


@pytest.mark.parametrize(
    "required,reserve",
    [
        (True, 0),
        (1.5, 0),
        (-1, 0),
        (1, True),
        (1, 1.5),
        (1, -1),
    ],
)
def test_assess_storage_rejects_invalid_byte_counts(
    tmp_path,
    required,
    reserve,
):
    with pytest.raises(ValueError):
        assess_storage(
            target_path=tmp_path,
            required_bytes=required,
            safety_reserve_bytes=reserve,
        )


def test_assess_storage_rejects_file_destination(tmp_path):
    target = tmp_path / "not-a-directory"
    target.write_text("test", encoding="utf-8")

    with pytest.raises(NotADirectoryError):
        assess_storage(
            target_path=target,
            required_bytes=100,
            safety_reserve_bytes=0,
        )


def test_storage_requirements_combine_same_filesystem(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
    "starfleet.environment.storage.assessment.shutil.disk_usage",
    lambda path: mock_disk_usage(
        total=20_000,
        used=10_000,
        free=10_000,
    ),
)

    installation = tmp_path / "application"
    packages = tmp_path / "packages"

    assessments = assess_storage_requirements(
        requirements=(
            (installation, 400, "installation"),
            (packages, 300, "download"),
        ),
        safety_reserve_bytes=100,
    )

    assert assessments["installation"] is assessments["download"]
    assert assessments["installation"].required_bytes == 700
    assert assessments["installation"].additional_paths == (
        str(packages.resolve()),
    )
    assert assessments["installation"].purposes == (
        "installation",
        "download",
    )


def test_storage_requirements_assess_separate_filesystems(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
    "starfleet.environment.storage.assessment.shutil.disk_usage",
    lambda path: mock_disk_usage(
        total=20_000,
        used=10_000,
        free=10_000,
    ),
)

    installation = tmp_path / "application"
    packages = tmp_path / "packages"
    installation.mkdir()
    packages.mkdir()

    real_stat = os.stat

    class StatProxy:
        def __init__(self, result, device_id):
            self._result = result
            self.st_dev = device_id

        def __getattr__(self, name):
            return getattr(self._result, name)

    def fake_stat(path, *args, **kwargs):
        result = real_stat(path, *args, **kwargs)

        try:
            candidate = Path(path)
        except TypeError:
            return result

        if candidate == packages:
            return StatProxy(result, result.st_dev + 1)

        return result

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.os.stat",
        fake_stat,
    )

    assessments = assess_storage_requirements(
        requirements=(
            (installation, 400, "installation"),
            (packages, 300, "download"),
        ),
        safety_reserve_bytes=100,
    )

    assert assessments["installation"] is not assessments["download"]
    assert assessments["installation"].required_bytes == 400
    assert assessments["download"].required_bytes == 300
    assert assessments["installation"].additional_paths == ()
    assert assessments["download"].additional_paths == ()
