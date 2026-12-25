"""Raw storage: a new file only when the data changed, and old files are never edited.

    data/raw/<dataset>/day=2026-12-24/20261225T060000000000Z_1a2b3c4d5e6f7a8b.xls

The name holds when we fetched it (UTC) and the start of a fingerprint of its content.
"""

import hashlib
import os
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

TIME_FORMAT = "%Y%m%dT%H%M%S%fZ"


@dataclass(frozen=True)
class Version:
    path: Path
    day: date
    fetched_at: datetime
    fingerprint: str


def fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()[:16]


def write_atomically(path: Path, data: bytes) -> None:
    """Write to a temporary name, then rename.

    If the laptop shuts down halfway, no half-written file looks finished.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


class RawStore:
    def __init__(self, root: Path):
        self.root = root

    def versions(self, dataset: str, day: date | None = None) -> list[Version]:
        """Saved versions of one day (or of every day), oldest first."""
        folder = f"day={day.isoformat()}" if day else "day=*"
        found = []
        for path in sorted((self.root / dataset).glob(f"{folder}/*")):
            if path.suffix == ".tmp":
                continue
            fetched, _, hash_ = path.stem.partition("_")
            found.append(
                Version(
                    path=path,
                    day=date.fromisoformat(path.parent.name.removeprefix("day=")),
                    fetched_at=datetime.strptime(fetched, TIME_FORMAT).replace(tzinfo=timezone.utc),
                    fingerprint=hash_,
                )
            )
        return found

    def saved_days(self, dataset: str) -> set[date]:
        return {version.day for version in self.versions(dataset)}

    def save(
        self, dataset: str, day: date, data: bytes, suffix: str, fetched_at: datetime | None = None
    ) -> Path | None:
        """Save a new version. Returns None if it matches the latest version.

        We compare with the latest only. If a value goes from A to B and back to A,
        all three steps really happened, so all three are kept.
        """
        fetched_at = (fetched_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        new = fingerprint(data)
        existing = self.versions(dataset, day)
        if existing and existing[-1].fingerprint == new:
            return None
        name = f"{fetched_at.strftime(TIME_FORMAT)}_{new}{suffix}"
        path = self.root / dataset / f"day={day.isoformat()}" / name
        write_atomically(path, data)
        return path
