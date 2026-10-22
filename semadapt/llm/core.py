"""Provider-neutral LLM requests with batching, a content-addressed cache and resumable handles.

A `Client` wraps one backend (Anthropic, OpenAI, recorded replay, or a fake). Requests are
grouped by the caller (one workflow round = one `submit`) and sent as a single provider
batch when `cfg.batch` is true (Anthropic Message Batches / OpenAI Batch API: about half
the price of synchronous calls). Every completed response is recorded in `cfg.cache_dir`,
so re-running a round costs nothing and a session can be replayed offline.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class Request:
    id: str
    prompt: str
    system: str = ""
    max_tokens: int = 4096
    temperature: float | None = None
    json: bool = False          # ask for a single JSON object as the reply


@dataclass
class Response:
    id: str
    text: str | None
    error: str | None = None
    usage: dict = field(default_factory=dict)


@dataclass
class LLMConfig:
    provider: str               # "anthropic" | "openai" | "recorded" | "fake"
    model: str
    api_key_env: str
    batch: bool = True
    poll_interval: float = 30
    max_wait: float = 86400
    cache_dir: str = "llm_cache"
    record: bool = True
    base_url: str | None = None


JSON_INSTRUCTION = "Reply with a single JSON object and nothing else."


def cache_key(provider: str, model: str, req: Request) -> str:
    payload = json.dumps([provider, model, req.system, req.prompt, req.max_tokens, req.temperature, req.json],
                         sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class BatchHandle:
    """Everything needed to collect a submitted round later (JSON-serializable)."""
    provider: str
    model: str
    batch_id: str | None                      # provider batch id (None if nothing was sent)
    requests: dict                            # custom_id -> Request as dict (pending only)
    done: dict = field(default_factory=dict)  # request id -> Response as dict (cache hits, sync results)
    order: list = field(default_factory=list)  # request ids in submission order

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "BatchHandle":
        return BatchHandle(d["provider"], d["model"], d.get("batch_id"), dict(d.get("requests", {})),
                           dict(d.get("done", {})), list(d.get("order", [])))


class TransientError(Exception):
    pass


def is_transient(exc: Exception) -> bool:
    """Rate limits, overload, 5xx, timeouts and connection failures are worth retrying."""
    if isinstance(exc, TransientError):
        return True
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status in (408, 409, 429) or status >= 500
    name = type(exc).__name__
    return name in ("APIConnectionError", "APITimeoutError", "RateLimitError", "InternalServerError",
                    "ConnectionError", "TimeoutError")


def with_retry(fn: Callable, attempts: int = 4, base_delay: float = 2.0, sleep: Callable = time.sleep):
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 — classified below
            if i == attempts - 1 or not is_transient(e):
                raise
            sleep(base_delay * (2 ** i))


def describe_error(exc: Exception) -> str:
    """Error text for Response.error — type and message only, never request headers or keys."""
    msg = str(exc)
    msg = re.sub(r"(sk-[A-Za-z0-9_\-]{6,})", "<redacted>", msg)
    return f"{type(exc).__name__}: {msg[:500]}"


class Cache:
    def __init__(self, root: str):
        self.root = Path(root)

    def path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict | None:
        p = self.path(key)
        if p.exists():
            return json.loads(p.read_text())
        return None

    def put(self, key: str, req: Request, resp: Response, provider: str, model: str):
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        rec = {"provider": provider, "model": model, "request": asdict(req), "response": asdict(resp)}
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
        os.replace(tmp, p)

    def manual(self, request_id: str) -> str | None:
        """Hand-written reply placed in `<cache_dir>/manual/<request id>.txt`."""
        safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", request_id)
        for name in (request_id, safe):
            p = self.root / "manual" / f"{name}.txt"
            if p.is_file():
                return p.read_text()
        return None


class Backend:
    """Provider adapter. `call` is synchronous; the batch trio is optional."""
    name = "backend"
    supports_batch = False

    def call(self, req: Request) -> Response:
        raise NotImplementedError

    def submit_batch(self, items: list[tuple[str, Request]]) -> str:
        raise NotImplementedError

    def status(self, batch_id: str) -> str:
        """'pending' | 'done'"""
        raise NotImplementedError

    def fetch(self, batch_id: str) -> dict:
        """custom_id -> Response; an optional "*" entry is the error for ids without a result."""
        raise NotImplementedError


class Client:
    def __init__(self, cfg: LLMConfig, backend: Backend, sleep: Callable = time.sleep):
        self.cfg = cfg
        self.backend = backend
        self.cache = Cache(cfg.cache_dir)
        self.sleep = sleep
        self.last_handle: BatchHandle | None = None

    # ------------------------------------------------------------ helpers
    def _key(self, req: Request) -> str:
        return cache_key(self.cfg.provider, self.cfg.model, req)

    def _cached(self, req: Request) -> Response | None:
        rec = self.cache.get(self._key(req))
        if rec is None or rec["response"].get("text") is None:
            return None
        r = rec["response"]
        return Response(req.id, r["text"], None, dict(r.get("usage", {}), cached=True))

    def _record(self, req: Request, resp: Response):
        if self.cfg.record and resp.error is None and resp.text is not None:
            self.cache.put(self._key(req), req, resp, self.cfg.provider, self.cfg.model)

    # --------------------------------------------------------------- API
    def submit(self, requests: list[Request]) -> BatchHandle:
        ids = [r.id for r in requests]
        if len(set(ids)) != len(ids):
            raise ValueError("request ids must be unique within a round")
        h = BatchHandle(self.cfg.provider, self.cfg.model, None, {}, {}, ids)
        pending = []
        for req in requests:
            hit = self._cached(req)
            if hit is not None:
                h.done[req.id] = asdict(hit)
            else:
                pending.append(req)
        if not pending:
            return h
        if self.cfg.batch and self.backend.supports_batch:
            items = [(f"r{i:05d}", req) for i, req in enumerate(pending)]
            h.requests = {cid: asdict(req) for cid, req in items}
            try:
                h.batch_id = with_retry(lambda: self.backend.submit_batch(items), sleep=self.sleep)
            except Exception as e:  # noqa: BLE001 — the whole round failed to submit
                err = describe_error(e)
                h.requests = {}
                for req in pending:
                    h.done[req.id] = asdict(Response(req.id, None, f"batch submission failed: {err}"))
            return h
        for req in pending:
            try:
                resp = with_retry(lambda req=req: self.backend.call(req), sleep=self.sleep)
            except Exception as e:  # noqa: BLE001 — one bad item never aborts the round
                resp = Response(req.id, None, describe_error(e))
            resp.id = req.id
            self._record(req, resp)
            h.done[req.id] = asdict(resp)
        return h

    def resume(self, handle: dict | BatchHandle) -> BatchHandle:
        return handle if isinstance(handle, BatchHandle) else BatchHandle.from_dict(handle)

    def poll(self, handle) -> str:
        h = self.resume(handle)
        if h.batch_id is None or not h.requests:
            return "done"
        try:
            return with_retry(lambda: self.backend.status(h.batch_id), sleep=self.sleep)
        except Exception:  # noqa: BLE001 — treat an unreachable provider as still pending
            return "pending"

    def results(self, handle) -> dict:
        h = self.resume(handle)
        out = {rid: Response(**d) for rid, d in h.done.items()}
        if h.batch_id is not None and h.requests:
            fetched = with_retry(lambda: self.backend.fetch(h.batch_id), sleep=self.sleep)
            for cid, rd in h.requests.items():
                req = Request(**rd)
                default = fetched.get("*") or Response(cid, None, "no result returned for this request")
                resp = fetched.get(cid) or default
                resp = Response(req.id, resp.text, resp.error, resp.usage)
                self._record(req, resp)
                out[req.id] = resp
        return {rid: out[rid] for rid in h.order if rid in out}

    def wait(self, handle, max_wait: float | None = None) -> str:
        h = self.resume(handle)
        limit = self.cfg.max_wait if max_wait is None else max_wait
        start = time.monotonic()
        while True:
            st = self.poll(h)
            if st == "done":
                return st
            if time.monotonic() - start >= limit:
                return st
            self.sleep(self.cfg.poll_interval)

    def run(self, requests: list[Request], wait: bool = True) -> dict:
        """Submit, wait (up to cfg.max_wait) and collect. Pending items come back with an
        error and can still be collected later from `self.last_handle` (persist its to_dict())."""
        h = self.submit(requests)
        self.last_handle = h
        if self.poll(h) == "done":
            return self.results(h)
        if wait and self.wait(h) == "done":
            return self.results(h)
        out = {rid: Response(**d) for rid, d in h.done.items()}
        for rd in h.requests.values():
            out[rd["id"]] = Response(rd["id"], None, f"pending: batch {h.batch_id} not finished")
        return {rid: out[rid] for rid in h.order if rid in out}
