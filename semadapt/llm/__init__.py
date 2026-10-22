"""Provider-neutral, batched LLM access (OpenAI and Claude). See docs/llm.md."""
from __future__ import annotations

from typing import Callable

from .config import load_config, load_dotenv
from .core import BatchHandle, Client, LLMConfig, Request, Response, cache_key

__all__ = ["BatchHandle", "Client", "LLMConfig", "Request", "Response", "cache_key", "load_config",
           "load_dotenv", "make_client"]


def make_client(cfg: LLMConfig, fn: Callable | None = None, sdk_client=None, sleep: Callable | None = None,
                fake_batch: bool = False) -> Client:
    """Build a client for `cfg.provider`.

    fn          -- for provider "fake": Request -> str | Response
    sdk_client  -- inject an SDK client object (tests); otherwise the real SDK is imported lazily
    fake_batch  -- for provider "fake": simulate a provider batch instead of sync calls
    """
    if cfg.provider == "anthropic":
        from .anthropic_backend import AnthropicBackend
        backend = AnthropicBackend(cfg, sdk_client)
    elif cfg.provider == "openai":
        from .openai_backend import OpenAIBackend
        backend = OpenAIBackend(cfg, sdk_client)
    elif cfg.provider == "recorded":
        from .offline import RecordedBackend
        backend = RecordedBackend(cfg)
    elif cfg.provider == "fake":
        from .offline import FakeBackend
        if fn is None:
            raise ValueError("provider 'fake' needs fn=")
        backend = FakeBackend(cfg, fn, batch=fake_batch)
    else:
        raise ValueError(f"unknown provider {cfg.provider!r}")
    kwargs = {} if sleep is None else {"sleep": sleep}
    return Client(cfg, backend, **kwargs)
