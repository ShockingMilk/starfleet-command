"""Centralized application storage location configuration."""

from dataclasses import dataclass
from pathlib import Path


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

    @classmethod
    def from_root(cls, root: Path) -> StorageLocations:
        """Build the standard directory layout from a chosen root."""

        root = root.expanduser()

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
