"""Raw storage: a new file only when the data changed, and old files are never edited.

    data/raw/<source>/region=NYIS/day=2026-12-24/20261225T060000000000Z_1a2b3c4d.json

The file name holds when we fetched it (UTC) and the start of a fingerprint of its data.
"""

import hashlib
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path


def fingerprint(content: object) -> str:
    """The same data always gives the same text, so two fetches are easy to compare."""
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RawStore:
    def __init__(self, root: Path):
        self.root = root

    def _region_dir(self, source: str, region: str) -> Path:
        return self.root / source / f"region={region}"

    def versions(self, source: str, region: str, day: date) -> list[Path]:
        """Every saved version of one day, oldest first (names start with the time)."""
        folder = self._region_dir(source, region) / f"day={day.isoformat()}"
        return sorted(folder.glob("*.json"))

    def saved_days(self, source: str, region: str) -> set[date]:
        """Days that have at least one saved version."""
        files = self._region_dir(source, region).glob("day=*/*.json")
        return {date.fromisoformat(f.parent.name.removeprefix("day=")) for f in files}

    def save(
        self,
        source: str,
        region: str,
        day: date,
        payload: dict,
        content: object,
        fetched_at: datetime | None = None,
    ) -> Path | None:
        """Save a new version. Returns None if the data matches the latest version.

        We compare with the latest version only. If a value changes from A to B and
        back to A, all three steps are real history and all three are kept.
        """
        fetched_at = (fetched_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
        new_hash = fingerprint(content)

        existing = self.versions(source, region, day)
        if existing:
            latest = json.loads(existing[-1].read_text(encoding="utf-8"))
            if latest["content_sha256"] == new_hash:
                return None

        record = {
            "source": source,
            "region": region,
            "day": day.isoformat(),
            "fetched_at": fetched_at.isoformat(),
            "content_sha256": new_hash,
            "payload": payload,
        }
        folder = self._region_dir(source, region) / f"day={day.isoformat()}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{fetched_at:%Y%m%dT%H%M%S%fZ}_{new_hash[:8]}.json"

        # Write to a temporary name, then rename. If the laptop shuts down halfway,
        # we never leave a half-written file that looks finished.
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
        os.replace(temporary, path)
        return path
