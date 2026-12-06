"""Centralized application storage location configuration."""

import os
from dataclasses import dataclass
from pathlib import Path


def _normalize_path(path: Path, label: str) -> Path:
    """Validate and normalize one configured storage path."""

    if not isinstance(path, Path):
        raise TypeError(f"{label} must be a Path.")

    return path.expanduser().resolve(strict=False)


def _path_key(path: Path) -> str:
    """Return a normalized, case-insensitive path comparison key."""

    return os.path.normpath(str(path)).replace("\\", "/").casefold()


def _is_within(parent: Path, child: Path) -> bool:
    """Return whether child is equal to or beneath parent."""

    parent_key = _path_key(parent).rstrip("/")
    child_key = _path_key(child).rstrip("/")

    if child_key == parent_key:
        return True

    return child_key.startswith(parent_key + "/")


@dataclass(frozen=True)
class StorageLocations:
    """Configured locations for application data."""

    root: Path
    application_data: Path
    database: Path
    assets: Path
    backups: Path
    cache: Path
    logs: Path

    def __post_init__(self) -> None:
        """Normalize paths and reject unsafe or overlapping layouts."""

        root = _normalize_path(self.root, "Storage root")

        child_fields = (
            "application_data",
            "database",
            "assets",
            "backups",
            "cache",
            "logs",
        )

        normalized_children: list[tuple[str, Path]] = []

        for field_name in child_fields:
            child = _normalize_path(
                getattr(self, field_name),
                f"{field_name} storage path",
            )

            if not _is_within(root, child) or _path_key(root) == _path_key(child):
                raise ValueError(
                    f"{field_name} must be a child location inside the "
                    "configured storage root."
                )

            normalized_children.append((field_name, child))

        for index, (first_name, first_path) in enumerate(normalized_children):
            for second_name, second_path in normalized_children[index + 1 :]:
                if (
                    _is_within(first_path, second_path)
                    or _is_within(second_path, first_path)
                ):
                    raise ValueError(
                        f"Storage locations {first_name} and {second_name} "
                        "must not overlap."
                    )

        object.__setattr__(self, "root", root)

        for field_name, path in normalized_children:
            object.__setattr__(self, field_name, path)

    @classmethod
    def from_root(cls, root: Path) -> StorageLocations:
        """Build the standard directory layout from a chosen root."""

        root = _normalize_path(root, "Storage root")

        return cls(
            root=root,
            application_data=root / "data",
            database=root / "database",
            assets=root / "assets",
            backups=root / "backups",
            cache=root / "cache",
            logs=root / "logs",
        )

    def all_locations(self) -> tuple[Path, ...]:
        """Return every configured storage location."""

        return (
            self.root,
            self.application_data,
            self.database,
            self.assets,
            self.backups,
            self.cache,
            self.logs,
        )
