"""Tests for installation approval."""

from collections import namedtuple
from dataclasses import replace

import pytest

from starfleet.environment.installation.approval import (
    APPROVAL_PHRASE,
    approve_installation_plan,
    fingerprint_plan,
    validate_approval,
)
from starfleet.environment.installation.dependencies import DependencySpec
from starfleet.environment.installation.planning import (
    create_installation_plan,
)

DiskUsage = namedtuple("DiskUsage", ("total", "used", "free"))


def create_plan(tmp_path, monkeypatch):
    """Create a plan that requires an installation."""

    monkeypatch.setattr(
        "starfleet.environment.storage.assessment.shutil.disk_usage",
        lambda path: DiskUsage(20_000, 5_000, 15_000),
    )

    dependency = DependencySpec(
        component_id="example",
        display_name="Example Software",
        category="required",
        minimum_version="1.0",
        estimated_download_bytes=100,
        estimated_install_bytes=200,
    )

    return create_installation_plan(
        dependencies=(dependency,),
        detections=(),
        destination=tmp_path,
        safety_reserve_bytes=100,
    )


def test_approval_requires_exact_confirmation(tmp_path, monkeypatch) -> None:
    plan = create_plan(tmp_path, monkeypatch)

    with pytest.raises(ValueError, match="confirmation"):
        approve_installation_plan(plan, "yes")


def test_valid_confirmation_creates_approval(tmp_path, monkeypatch) -> None:
    plan = create_plan(tmp_path, monkeypatch)

    approval = approve_installation_plan(
        plan,
        APPROVAL_PHRASE,
    )

    assert approval.approved is True
    assert validate_approval(plan, approval)


def test_approval_is_invalidated_when_plan_changes(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)
    approval = approve_installation_plan(plan, APPROVAL_PHRASE)

    changed_plan = replace(
        plan,
        destination=str(tmp_path / "different"),
    )

    assert fingerprint_plan(changed_plan) != fingerprint_plan(plan)
    assert validate_approval(changed_plan, approval) is False


def test_plan_that_needs_review_cannot_be_approved(
    tmp_path,
    monkeypatch,
) -> None:
    plan = create_plan(tmp_path, monkeypatch)

    changed_storage = replace(
        plan,
        items=(
            replace(
                plan.items[0],
                status="review_required",
            ),
        ),
    )

    with pytest.raises(ValueError, match="not ready"):
        approve_installation_plan(
            changed_storage,
            APPROVAL_PHRASE,
        )
