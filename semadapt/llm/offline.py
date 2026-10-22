"""Offline backends: `recorded` replays the cache / hand-written replies; `fake` calls a function."""
from __future__ import annotations

from typing import Callable

from .core import Backend, Cache, LLMConfig, Request, Response, cache_key

REPLAY_PROVIDERS = ("anthropic", "openai", "fake")


class RecordedBackend(Backend):
    """Never touches the network. Looks up a response recorded by any provider for the
    same model and request, else `<cache_dir>/manual/<request id>.txt`."""
    name = "recorded"

    def __init__(self, cfg: LLMConfig):
        self.cfg = cfg
        self.cache = Cache(cfg.cache_dir)

    def call(self, req: Request) -> Response:
        for prov in REPLAY_PROVIDERS:
            rec = self.cache.get(cache_key(prov, self.cfg.model, req))
            if rec and rec["response"].get("text") is not None:
                return Response(req.id, rec["response"]["text"], None,
                                dict(rec["response"].get("usage", {}), replayed_from=prov))
        manual = self.cache.manual(req.id)
        if manual is not None:
            return Response(req.id, manual, None, {"replayed_from": "manual"})
        return Response(req.id, None, f"no recorded response for request {req.id!r} "
                                      f"(add {self.cfg.cache_dir}/manual/{req.id}.txt)")


class FakeBackend(Backend):
    """Test double: `fn(Request) -> str | Response`. `batch=True` simulates a provider batch
    that finishes after `polls_until_done` polls."""
    name = "fake"

    def __init__(self, cfg: LLMConfig, fn: Callable, batch: bool = False, polls_until_done: int = 1):
        self.cfg = cfg
        self.fn = fn
        self.supports_batch = batch
        self.polls_until_done = polls_until_done
        self.batches: dict = {}
        self.calls = 0

    def call(self, req: Request) -> Response:
        self.calls += 1
        out = self.fn(req)
        return out if isinstance(out, Response) else Response(req.id, out)

    def submit_batch(self, items) -> str:
        bid = f"fakebatch_{len(self.batches)}"
        self.batches[bid] = {"items": list(items), "polls": 0}
        return bid

    def status(self, batch_id: str) -> str:
        b = self.batches[batch_id]
        b["polls"] += 1
        return "done" if b["polls"] >= self.polls_until_done else "pending"

    def fetch(self, batch_id: str) -> dict:
        out = {}
        for cid, req in self.batches[batch_id]["items"]:
            try:
                r = self.call(req)
                out[cid] = Response(cid, r.text, r.error, r.usage)
            except Exception as e:  # noqa: BLE001
                out[cid] = Response(cid, None, f"{type(e).__name__}: {e}")
        return out
