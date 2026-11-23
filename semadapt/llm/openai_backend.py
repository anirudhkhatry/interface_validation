"""OpenAI backend: Chat Completions (sync) and the Batch API (JSONL upload, ~50% price)."""
from __future__ import annotations

import json
import os

from .core import JSON_INSTRUCTION, Backend, LLMConfig, Request, Response

ENDPOINT = "/v1/chat/completions"


def chat_body(model: str, req: Request) -> dict:
    messages = []
    system = req.system
    if req.json:
        system = f"{system}\n\n{JSON_INSTRUCTION}".strip()
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": req.prompt})
    body = {"model": model, "messages": messages, "max_completion_tokens": req.max_tokens}
    if req.temperature is not None:
        body["temperature"] = req.temperature
    if req.json:
        body["response_format"] = {"type": "json_object"}
    return body


def batch_jsonl(model: str, items) -> str:
    lines = [json.dumps({"custom_id": cid, "method": "POST", "url": ENDPOINT, "body": chat_body(model, req)},
                        ensure_ascii=False) for cid, req in items]
    return "\n".join(lines) + "\n"


def completion_to_response(rid: str, body: dict) -> Response:
    choices = body.get("choices") or []
    usage = dict(body.get("usage") or {})
    if not choices:
        return Response(rid, None, "no choices in completion", usage)
    ch = choices[0]
    usage["finish_reason"] = ch.get("finish_reason")
    msg = ch.get("message") or {}
    if msg.get("refusal"):
        return Response(rid, None, f"refusal: {msg['refusal']}", usage)
    err = "output truncated at max_completion_tokens" if ch.get("finish_reason") == "length" else None
    return Response(rid, msg.get("content"), err, usage)


def _as_dict(obj) -> dict:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    return json.loads(json.dumps(obj, default=lambda o: o.__dict__))


def _file_text(content) -> str:
    if isinstance(content, (bytes, bytearray)):
        return content.decode()
    if isinstance(content, str):
        return content
    text = getattr(content, "text", None)
    return text() if callable(text) else text


class OpenAIBackend(Backend):
    name = "openai"
    supports_batch = True

    def __init__(self, cfg: LLMConfig, sdk_client=None):
        self.cfg = cfg
        if sdk_client is None:
            import openai  # lazy: only needed when this provider is used
            kwargs = {}
            key = os.environ.get(cfg.api_key_env) if cfg.api_key_env else None
            if key:
                kwargs["api_key"] = key
            if cfg.base_url:
                kwargs["base_url"] = cfg.base_url
            # gzip only: the installed httpx2's zstd/brotli decoder fails on compressed 200 responses
            # ("TypeError: process() takes no keyword arguments")
            kwargs["default_headers"] = {"Accept-Encoding": "gzip, deflate"}
            sdk_client = openai.OpenAI(**kwargs)
        self.client = sdk_client

    def call(self, req: Request) -> Response:
        comp = self.client.chat.completions.create(**chat_body(self.cfg.model, req))
        return completion_to_response(req.id, _as_dict(comp))

    def submit_batch(self, items) -> str:
        data = batch_jsonl(self.cfg.model, items).encode()
        f = self.client.files.create(file=("semadapt_batch.jsonl", data), purpose="batch")
        b = self.client.batches.create(input_file_id=f.id, endpoint=ENDPOINT, completion_window="24h")
        return b.id

    def status(self, batch_id: str) -> str:
        b = self.client.batches.retrieve(batch_id)
        return "done" if b.status in ("completed", "failed", "expired", "cancelled") else "pending"

    def fetch(self, batch_id: str) -> dict:
        b = self.client.batches.retrieve(batch_id)
        out = {}
        for fid in (getattr(b, "output_file_id", None), getattr(b, "error_file_id", None)):
            if not fid:
                continue
            for line in _file_text(self.client.files.content(fid)).splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                cid = rec.get("custom_id")
                resp = rec.get("response") or {}
                if rec.get("error"):
                    e = rec["error"]
                    out[cid] = Response(cid, None, f"errored ({e.get('code')}): {e.get('message', '')}")
                elif resp.get("status_code", 200) != 200:
                    err = (resp.get("body") or {}).get("error") or {}
                    out[cid] = Response(cid, None, f"HTTP {resp.get('status_code')}: {err.get('message', '')}")
                else:
                    out[cid] = completion_to_response(cid, resp.get("body") or {})
        if b.status in ("failed", "expired", "cancelled"):
            errs = getattr(b, "errors", None)
            out["*"] = Response("*", None, f"batch {b.status}" + (f": {errs}" if errs else ""))
        return out
