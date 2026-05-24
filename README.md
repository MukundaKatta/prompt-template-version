# prompt-template-version

[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/prompt-template-version.svg)](https://pypi.org/project/prompt-template-version/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

**Semver-pin your LLM system prompts.** Register a prompt with a `MAJOR.MINOR.PATCH` version, retrieve by name + version, persist to JSON.

```python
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

prompt = reg.get("research_system")              # default version
v1     = reg.get("research_system", "1.0.0")     # explicit pin

print(prompt.name, prompt.version, prompt.content_sha256[:8])
print(reg.versions("research_system"))           # ["1.0.0", "1.1.0"]
```

## Why

When you ship an LLM feature, the prompt is the source code. You wouldn't run prod without a git SHA; don't run prod without a prompt version.

`prompt-template-version` is a 200-line registry that gives you:

- semver-style ordering, so `1.10.0 > 1.2.0` not the other way around
- a stable `content_sha256` on every version, ideal for trace correlation
- one JSON file per prompt name, easy to commit + diff
- separate "default" (what `get()` returns) from "latest semver" (what `latest()` returns), so you can register an experimental version without auto-promoting it

Zero deps. Persists to a directory if you give it one. Pure-memory otherwise.

## Install

```bash
pip install prompt-template-version
```

## API

```python
reg = PromptRegistry(storage_dir=None, clock=time.time)

# writes
reg.register(name, version, content, notes="", set_default=True) -> PromptVersion
reg.set_default(name, version)

# reads
reg.get(name, version=None) -> PromptVersion        # default or pin
reg.latest(name) -> PromptVersion                   # highest semver
reg.versions(name) -> list[str]                     # ascending semver
reg.history(name) -> list[PromptVersion]            # by created_at
reg.names() -> list[str]
reg.default_version(name) -> str
name in reg                                         # bool

# helpers
parse_semver("1.2.3") -> (1, 2, 3)
PromptVersion.hash_content(s) -> "<sha256 hex>"
```

The on-disk format for each prompt is one JSON file:

```json
{
  "name": "research_system",
  "default": "1.1.0",
  "versions": {
    "1.0.0": { "content": "...", "notes": "...", "created_at": ..., "content_sha256": "..." },
    "1.1.0": { ... }
  }
}
```

Commit `prompts/` to your repo and prompt changes go through code review like everything else.

## Companion libraries

- [`agentprompt-rs`](https://github.com/MukundaKatta/agentprompt-rs) — Jinja2-style LLM templates; pair the rendered output with this registry to pin both the template and the rendered prompt.
- [`agenttrace`](https://github.com/MukundaKatta/agenttrace) — record the `content_sha256` on every run so traces stay linked to the exact prompt that ran.

## License

MIT
