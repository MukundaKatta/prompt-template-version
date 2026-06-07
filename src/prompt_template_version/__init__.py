"""prompt-template-version - semver-pin LLM system prompts.

Versioning prompts is the move that lets you A/B test a change, roll back
a regression, and look at a trace from three weeks ago and know exactly
which prompt text it ran against. This is a tiny registry that gives you
that without pulling in a yaml/jinja/template stack.

    from prompt_template_version import PromptRegistry

    reg = PromptRegistry(storage_dir="prompts/")

    reg.register(
        "research_system",
        version="1.0.0",
        content="You are a research agent. Cite sources.",
    )
    reg.register(
        "research_system",
        version="1.1.0",
        content="You are a research agent. Cite sources and quote them.",
        notes="added quote requirement after eval showed too many bare citations",
        set_default=True,
    )

    p = reg.get("research_system")              # 1.1.0 (default)
    p = reg.get("research_system", "1.0.0")     # explicit pin

    print(p.name, p.version, p.content_sha256[:8])
    print(reg.versions("research_system"))      # ["1.0.0", "1.1.0"]

With `storage_dir`, each prompt name persists as `<name>.json` containing
all versions plus the current default. In-memory only if `storage_dir` is
None.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__version__ = "0.1.0"
__all__ = [
    "PromptRegistry",
    "PromptVersion",
    "PromptNotFound",
    "VersionNotFound",
    "InvalidVersion",
    "InvalidName",
    "parse_semver",
]


# ---- semver helper ---------------------------------------------------------


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse 'MAJOR.MINOR.PATCH' into a tuple. Raise InvalidVersion on bad input."""
    parts = version.split(".")
    if len(parts) != 3:
        raise InvalidVersion(version)
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError as exc:
        raise InvalidVersion(version) from exc


def _validate_name(name: str) -> None:
    """Reject names that are empty/whitespace or unsafe as a `<name>.json` filename.

    A prompt name becomes a filename when ``storage_dir`` is set. Empty names
    produce a stray ``.json`` file, and path separators would either write
    outside the storage directory or raise a confusing ``FileNotFoundError``
    mid-write, leaving the in-memory and on-disk state inconsistent.
    """
    if not isinstance(name, str) or not name.strip():
        raise InvalidName(name)
    if name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
        raise InvalidName(name)


class InvalidVersion(ValueError):
    """Raised when a version string is not MAJOR.MINOR.PATCH integers."""

    def __init__(self, version: str):
        self.version = version
        super().__init__(f"not a valid MAJOR.MINOR.PATCH version: {version!r}")


class InvalidName(ValueError):
    """Raised when a prompt name is empty or unsafe as a `<name>.json` filename."""

    def __init__(self, name: object):
        self.name = name
        super().__init__(f"not a valid prompt name: {name!r}")


class PromptNotFound(KeyError):
    """Raised when no prompt with the given name is registered."""

    def __init__(self, name: str):
        self.name = name
        super().__init__(name)


class VersionNotFound(KeyError):
    """Raised when the name exists but the requested version does not."""

    def __init__(self, name: str, version: str):
        self.name = name
        self.version = version
        super().__init__(f"{name}@{version}")


# ---- PromptVersion ---------------------------------------------------------


@dataclass(frozen=True)
class PromptVersion:
    """One registered version of a named prompt."""

    name: str
    version: str
    content: str
    notes: str = ""
    created_at: float = 0.0
    content_sha256: str = ""

    @staticmethod
    def hash_content(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "content": self.content,
            "notes": self.notes,
            "created_at": self.created_at,
            "content_sha256": self.content_sha256,
        }

    @classmethod
    def from_dict(cls, obj: dict[str, Any]) -> "PromptVersion":
        content = obj["content"]
        actual = cls.hash_content(content)
        stored = obj.get("content_sha256", "") or actual
        if stored != actual:
            # The whole point of content_sha256 is trace correlation; a hash
            # that no longer matches its content means the file is corrupt or
            # was tampered with. Surface that instead of loading a wrong hash.
            raise ValueError(
                f"content_sha256 mismatch for {obj.get('name')!r}@"
                f"{obj.get('version')!r}: stored {stored!r}, computed {actual!r}"
            )
        return cls(
            name=obj["name"],
            version=obj["version"],
            content=content,
            notes=obj.get("notes", ""),
            created_at=float(obj.get("created_at", 0.0)),
            content_sha256=stored,
        )


# ---- Registry --------------------------------------------------------------


@dataclass
class _Entry:
    name: str
    versions: dict[str, PromptVersion] = field(default_factory=dict)
    default: str | None = None


class PromptRegistry:
    """Versioned named-prompt registry.

    Args:
        storage_dir: optional directory where each prompt name persists as
            `<name>.json`. If None, the registry is purely in-memory.
        clock: optional callable returning epoch seconds for `created_at`.
    """

    def __init__(
        self,
        storage_dir: str | os.PathLike | None = None,
        *,
        clock=time.time,
    ) -> None:
        self._dir: Path | None = Path(storage_dir) if storage_dir is not None else None
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        if self._dir is not None and self._dir.exists():
            self._load_all()

    # ---- writes -------------------------------------------------------

    def register(
        self,
        name: str,
        version: str,
        content: str,
        *,
        notes: str = "",
        set_default: bool = True,
    ) -> PromptVersion:
        """Add a new version. By default makes it the new default."""
        _validate_name(name)
        parse_semver(version)
        entry = self._entries.setdefault(name, _Entry(name=name))
        if version in entry.versions:
            raise ValueError(f"version {version!r} already registered for {name!r}")
        pv = PromptVersion(
            name=name,
            version=version,
            content=content,
            notes=notes,
            created_at=self._clock(),
            content_sha256=PromptVersion.hash_content(content),
        )
        entry.versions[version] = pv
        if set_default or entry.default is None:
            entry.default = version
        self._maybe_save(name, entry)
        return pv

    def set_default(self, name: str, version: str) -> None:
        entry = self._must_get_entry(name)
        if version not in entry.versions:
            raise VersionNotFound(name, version)
        entry.default = version
        self._maybe_save(name, entry)

    # ---- reads --------------------------------------------------------

    def get(self, name: str, version: str | None = None) -> PromptVersion:
        entry = self._must_get_entry(name)
        if version is None:
            assert entry.default is not None
            return entry.versions[entry.default]
        if version not in entry.versions:
            raise VersionNotFound(name, version)
        return entry.versions[version]

    def latest(self, name: str) -> PromptVersion:
        """Return the *highest semver* version, not the default."""
        entry = self._must_get_entry(name)
        sorted_versions = sorted(entry.versions, key=parse_semver)
        return entry.versions[sorted_versions[-1]]

    def versions(self, name: str) -> list[str]:
        """Sorted (ascending) list of registered versions."""
        entry = self._must_get_entry(name)
        return sorted(entry.versions, key=parse_semver)

    def history(self, name: str) -> list[PromptVersion]:
        """All versions, ordered by created_at ascending."""
        entry = self._must_get_entry(name)
        return sorted(entry.versions.values(), key=lambda v: v.created_at)

    def names(self) -> list[str]:
        return sorted(self._entries)

    def default_version(self, name: str) -> str:
        entry = self._must_get_entry(name)
        assert entry.default is not None
        return entry.default

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._entries

    # ---- internals ----------------------------------------------------

    def _must_get_entry(self, name: str) -> _Entry:
        entry = self._entries.get(name)
        if entry is None:
            raise PromptNotFound(name)
        return entry

    def _maybe_save(self, name: str, entry: _Entry) -> None:
        if self._dir is None:
            return
        self._dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "name": entry.name,
            "default": entry.default,
            "versions": {v: pv.to_dict() for v, pv in entry.versions.items()},
        }
        (self._dir / f"{name}.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )

    def _load_all(self) -> None:
        assert self._dir is not None
        for path in self._dir.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            name = payload["name"]
            entry = _Entry(name=name, default=payload.get("default"))
            for v, raw in payload.get("versions", {}).items():
                entry.versions[v] = PromptVersion.from_dict(raw)
            if entry.default is None and entry.versions:
                # restore default = highest semver if missing
                entry.default = sorted(entry.versions, key=parse_semver)[-1]
            self._entries[name] = entry
