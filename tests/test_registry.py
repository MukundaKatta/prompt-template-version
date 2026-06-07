"""Tests for prompt_template_version.PromptRegistry."""

from __future__ import annotations

import json

import pytest

from prompt_template_version import (
    InvalidName,
    InvalidVersion,
    PromptNotFound,
    PromptRegistry,
    PromptVersion,
    VersionNotFound,
    parse_semver,
)


# ---- semver ---------------------------------------------------------------


def test_parse_semver_round_trip():
    assert parse_semver("1.2.3") == (1, 2, 3)
    assert parse_semver("0.0.1") == (0, 0, 1)
    assert parse_semver("10.20.30") == (10, 20, 30)


@pytest.mark.parametrize("bad", ["1.2", "1.2.3.4", "a.b.c", "v1.2.3", "1.2.x", ""])
def test_parse_semver_rejects_bad(bad):
    with pytest.raises(InvalidVersion):
        parse_semver(bad)


# ---- register / get -------------------------------------------------------


def test_register_returns_prompt_version():
    reg = PromptRegistry()
    pv = reg.register("sys", "1.0.0", "You are a helpful agent.")
    assert isinstance(pv, PromptVersion)
    assert pv.name == "sys"
    assert pv.version == "1.0.0"
    assert pv.content_sha256 == PromptVersion.hash_content("You are a helpful agent.")


def test_get_returns_default_when_no_version():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "v1")
    reg.register("sys", "1.1.0", "v1.1")
    assert reg.get("sys").version == "1.1.0"


def test_get_explicit_version():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "v1")
    reg.register("sys", "1.1.0", "v1.1")
    assert reg.get("sys", "1.0.0").content == "v1"


def test_register_duplicate_version_rejected():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "v1")
    with pytest.raises(ValueError):
        reg.register("sys", "1.0.0", "different content")


def test_register_invalid_version_rejected():
    reg = PromptRegistry()
    with pytest.raises(InvalidVersion):
        reg.register("sys", "1.0", "x")


def test_prompt_not_found_raises():
    reg = PromptRegistry()
    with pytest.raises(PromptNotFound):
        reg.get("missing")


def test_version_not_found_raises():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "v")
    with pytest.raises(VersionNotFound):
        reg.get("sys", "9.9.9")


# ---- default management ---------------------------------------------------


def test_set_default_changes_what_get_returns():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "old")
    reg.register("sys", "1.1.0", "new")
    assert reg.get("sys").version == "1.1.0"
    reg.set_default("sys", "1.0.0")
    assert reg.get("sys").version == "1.0.0"


def test_register_set_default_false_keeps_existing_default():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "old")
    reg.register("sys", "1.1.0", "experimental", set_default=False)
    assert reg.get("sys").version == "1.0.0"


def test_set_default_unknown_version_raises():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "v")
    with pytest.raises(VersionNotFound):
        reg.set_default("sys", "9.9.9")


# ---- listing / history ----------------------------------------------------


def test_versions_sorted_ascending():
    reg = PromptRegistry()
    reg.register("sys", "2.0.0", "x")
    reg.register("sys", "1.0.0", "x")
    reg.register("sys", "1.10.0", "x")
    assert reg.versions("sys") == ["1.0.0", "1.10.0", "2.0.0"]


def test_latest_returns_highest_semver_not_default():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "x")
    reg.register("sys", "2.0.0", "y", set_default=False)
    assert reg.get("sys").version == "1.0.0"  # default is still 1.0.0
    assert reg.latest("sys").version == "2.0.0"


def test_history_ordered_by_created_at(monkeypatch):
    clock = iter([1.0, 2.0, 3.0])
    reg = PromptRegistry(clock=lambda: next(clock))
    reg.register("sys", "2.0.0", "a")  # registered first, created_at=1
    reg.register("sys", "1.0.0", "b")  # registered second
    reg.register("sys", "1.5.0", "c")  # registered third
    h = reg.history("sys")
    assert [pv.version for pv in h] == ["2.0.0", "1.0.0", "1.5.0"]


def test_names_lists_all_registered_prompts():
    reg = PromptRegistry()
    reg.register("a", "1.0.0", "x")
    reg.register("b", "1.0.0", "x")
    assert reg.names() == ["a", "b"]


def test_contains_check():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "x")
    assert "sys" in reg
    assert "nope" not in reg


# ---- content hash --------------------------------------------------------


def test_hash_content_stable():
    h1 = PromptVersion.hash_content("hello")
    h2 = PromptVersion.hash_content("hello")
    assert h1 == h2
    assert len(h1) == 64


def test_hash_changes_with_content():
    h1 = PromptVersion.hash_content("hello")
    h2 = PromptVersion.hash_content("hello!")
    assert h1 != h2


# ---- persistence ---------------------------------------------------------


def test_storage_persists_to_json_file(tmp_path):
    reg = PromptRegistry(storage_dir=str(tmp_path))
    reg.register("sys", "1.0.0", "content here", notes="initial")
    p = tmp_path / "sys.json"
    assert p.exists()
    data = json.loads(p.read_text("utf-8"))
    assert data["name"] == "sys"
    assert data["default"] == "1.0.0"
    assert data["versions"]["1.0.0"]["content"] == "content here"


def test_storage_loads_existing_on_construct(tmp_path):
    reg1 = PromptRegistry(storage_dir=str(tmp_path))
    reg1.register("sys", "1.0.0", "v")

    reg2 = PromptRegistry(storage_dir=str(tmp_path))
    assert "sys" in reg2
    assert reg2.get("sys").content == "v"


def test_storage_creates_dir_on_first_register(tmp_path):
    new_dir = tmp_path / "fresh"
    reg = PromptRegistry(storage_dir=str(new_dir))
    assert not new_dir.exists()
    reg.register("sys", "1.0.0", "v")
    assert new_dir.exists()
    assert (new_dir / "sys.json").exists()


def test_in_memory_when_no_storage_dir():
    reg = PromptRegistry()
    reg.register("sys", "1.0.0", "v")
    # No filesystem side effects to verify; just sanity check the API
    assert reg.get("sys").content == "v"


# ---- name validation ------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "   ", ".", "..", "a/b", "a\\b", "x\0y"])
def test_register_rejects_unsafe_name(bad):
    reg = PromptRegistry()
    with pytest.raises(InvalidName):
        reg.register(bad, "1.0.0", "x")


def test_register_unsafe_name_does_not_persist(tmp_path):
    # A name with a path separator must not write outside (or break) storage,
    # and must not leave a half-registered entry behind.
    reg = PromptRegistry(storage_dir=str(tmp_path))
    with pytest.raises(InvalidName):
        reg.register("evil/../escape", "1.0.0", "x")
    assert reg.names() == []
    assert list(tmp_path.iterdir()) == []


# ---- hash integrity on load ----------------------------------------------


def test_from_dict_recomputes_missing_hash():
    pv = PromptVersion.from_dict({"name": "sys", "version": "1.0.0", "content": "hi"})
    assert pv.content_sha256 == PromptVersion.hash_content("hi")


def test_from_dict_rejects_mismatched_hash():
    with pytest.raises(ValueError):
        PromptVersion.from_dict(
            {
                "name": "sys",
                "version": "1.0.0",
                "content": "real content",
                "content_sha256": "deadbeef" * 8,
            }
        )


def test_load_rejects_tampered_content_hash(tmp_path):
    reg = PromptRegistry(storage_dir=str(tmp_path))
    reg.register("sys", "1.0.0", "real content")
    p = tmp_path / "sys.json"
    data = json.loads(p.read_text("utf-8"))
    data["versions"]["1.0.0"]["content_sha256"] = "deadbeef" * 8
    p.write_text(json.dumps(data), "utf-8")
    with pytest.raises(ValueError):
        PromptRegistry(storage_dir=str(tmp_path))
