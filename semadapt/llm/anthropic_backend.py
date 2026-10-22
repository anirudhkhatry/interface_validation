"""Claude backend: Messages API (sync) and Message Batches API (batch, ~50% price)."""
from __future__ import annotations

import os

from .core import JSON_INSTRUCTION, Backend, LLMConfig, Request, Response


def _system(req: Request) -> str:
    parts = [req.system] if req.system else []
    if req.json:
        parts.append(JSON_INSTRUCTION)
    return "\n\n".join(parts)


def message_params(model: str, req: Request) -> dict:
    """Messages API parameters for one request (shared by sync calls and batch items)."""
    params = {"model": model, "max_tokens": req.max_tokens,
              "messages": [{"role": "user", "content": req.prompt}]}
    system = _system(req)
    if system:
        params["system"] = system
    if req.temperature is not None:  # sampling parameters are rejected by newer models; only send when asked
        params["temperature"] = req.temperature
    return params


def _usage(msg) -> dict:
    u = getattr(msg, "usage", None)
    out = {"stop_reason": getattr(msg, "stop_reason", None)}
    if u is not None:
        for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            v = getattr(u, k, None)
            if v is not None:
                out[k] = v
    return out


def message_to_response(rid: str, msg) -> Response:
    usage = _usage(msg)
    if getattr(msg, "stop_reason", None) == "refusal":
        details = getattr(msg, "stop_details", None)
        cat = getattr(details, "category", None) if details is not None else None
        return Response(rid, None, f"refusal (category: {cat})", usage)
    text = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text")
    err = "output truncated at max_tokens" if usage.get("stop_reason") == "max_tokens" else None
    return Response(rid, text, err, usage)


class AnthropicBackend(Backend):
    name = "anthropic"
    supports_batch = True

    def __init__(self, cfg: LLMConfig, sdk_client=None):
        self.cfg = cfg
        if sdk_client is None:
            import anthropic  # lazy: only needed when this provider is used
            kwargs = {}
            key = os.environ.get(cfg.api_key_env) if cfg.api_key_env else None
            if key:
                kwargs["api_key"] = key
            # without an explicit key the SDK resolves other credential sources (e.g. `ant auth login`)
            if cfg.base_url:
                kwargs["base_url"] = cfg.base_url
            sdk_client = anthropic.Anthropic(**kwargs)
        self.client = sdk_client

    def call(self, req: Request) -> Response:
        msg = self.client.messages.create(**message_params(self.cfg.model, req))
        return message_to_response(req.id, msg)

    def submit_batch(self, items) -> str:
        requests = [{"custom_id": cid, "params": message_params(self.cfg.model, req)} for cid, req in items]
        batch = self.client.messages.batches.create(requests=requests)
        return batch.id

    def status(self, batch_id: str) -> str:
        b = self.client.messages.batches.retrieve(batch_id)
        return "done" if b.processing_status == "ended" else "pending"

    def fetch(self, batch_id: str) -> dict:
        out = {}
        for entry in self.client.messages.batches.results(batch_id):  # any order: key by custom_id
            cid, res = entry.custom_id, entry.result
            if res.type == "succeeded":
                out[cid] = message_to_response(cid, res.message)
            elif res.type == "errored":
                e = getattr(res, "error", None)
                inner = getattr(e, "error", e)
                etype = getattr(inner, "type", None) or getattr(e, "type", "error")
                emsg = getattr(inner, "message", "") or ""
                out[cid] = Response(cid, None, f"errored ({etype}): {emsg}".strip())
            else:  # canceled / expired
                out[cid] = Response(cid, None, f"{res.type}: resubmit")
        return out
