"""One place for LLM settings: `llm.toml` (+ secrets in `.env`), overridable by env vars.

Lookup order for the config file: explicit path, `$SEMADAPT_LLM_CONFIG`, `<repo>/llm.toml`.
`.env` in the repo root is read with a minimal KEY=VALUE parser; variables already set in
the environment win. Keys are only ever read from the environment, never stored.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from .core import LLMConfig

ROOT = Path(__file__).resolve().parents[2]

DEFAULTS = {
    "anthropic": {"model": "claude-opus-5-5", "api_key_env": "ANTHROPIC_API_KEY"},
    "openai": {"model": "gpt-5", "api_key_env": "OPENAI_API_KEY"},
    "recorded": {"model": "claude-opus-5-5", "api_key_env": ""},
    "fake": {"model": "fake", "api_key_env": ""},
}
FIELDS = ("model", "api_key_env", "batch", "poll_interval", "max_wait", "cache_dir", "record", "base_url")


def load_dotenv(path: Path | str | None = None) -> dict:
    p = Path(path) if path else ROOT / ".env"
    loaded = {}
    if not p.is_file():
        return loaded
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k and k not in os.environ:
            os.environ[k] = v
            loaded[k] = True
    return loaded


def load_config(path: str | None = None) -> LLMConfig:
    """Read the config; `[anthropic]` / `[openai]` sections hold per-provider settings,
    top-level keys apply to all. Env: SEMADAPT_LLM_PROVIDER, SEMADAPT_LLM_MODEL."""
    load_dotenv()
    candidates = [path, os.environ.get("SEMADAPT_LLM_CONFIG"), str(ROOT / "llm.toml")]
    data = {}
    for c in candidates:
        if c and Path(c).is_file():
            data = tomllib.loads(Path(c).read_text())
            break
    provider = os.environ.get("SEMADAPT_LLM_PROVIDER") or data.get("provider") or "recorded"
    if provider not in DEFAULTS:
        raise ValueError(f"unknown LLM provider {provider!r} (expected one of {sorted(DEFAULTS)})")
    settings = dict(DEFAULTS[provider])
    settings.update({k: v for k, v in data.items() if k in FIELDS})
    section = data.get(provider, {})
    settings.update({k: v for k, v in section.items() if k in FIELDS})
    if os.environ.get("SEMADAPT_LLM_MODEL"):
        settings["model"] = os.environ["SEMADAPT_LLM_MODEL"]
    cache_dir = settings.get("cache_dir", "llm_cache")
    if not Path(cache_dir).is_absolute():
        settings["cache_dir"] = str(ROOT / cache_dir)
    return LLMConfig(provider=provider, **settings)
