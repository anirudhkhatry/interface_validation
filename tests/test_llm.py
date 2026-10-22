"""LLM layer: payload building for both providers, batching, cache, replay, resume, errors (offline)."""
import json
from types import SimpleNamespace as NS

import pytest

from semadapt.llm import LLMConfig, Request, load_config, make_client
from semadapt.llm.anthropic_backend import message_params
from semadapt.llm.openai_backend import batch_jsonl, chat_body

NOSLEEP = lambda s: None  # noqa: E731


def cfg(tmp_path, provider, **kw):
    base = dict(model={"anthropic": "claude-opus-5", "openai": "gpt-5"}.get(provider, "m"),
                api_key_env="", cache_dir=str(tmp_path / "cache"), poll_interval=0)
    base.update(kw)
    return LLMConfig(provider=provider, **base)


# ------------------------------------------------------------ fake SDKs


def _anthropic_msg(text, stop="end_turn"):
    return NS(content=[NS(type="thinking", thinking=""), NS(type="text", text=text)], stop_reason=stop,
              stop_details=None, usage=NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                                          cache_creation_input_tokens=0))


class FakeAnthropic:
    def __init__(self, reply=lambda params: "ok", ends_after=1):
        self.created, self.sync_calls, self.polls = [], [], 0
        self.reply, self.ends_after = reply, ends_after
        outer = self

        class Batches:
            def create(self, requests):
                outer.created.append(requests)
                return NS(id=f"msgbatch_{len(outer.created)}", processing_status="in_progress")

            def retrieve(self, bid):
                outer.polls += 1
                return NS(id=bid, processing_status="ended" if outer.polls >= outer.ends_after else "in_progress")

            def results(self, bid):
                reqs = outer.created[int(bid.split("_")[1]) - 1]
                for r in reversed(reqs):  # any order
                    out = outer.reply(r["params"])
                    if isinstance(out, Exception):
                        yield NS(custom_id=r["custom_id"], result=NS(
                            type="errored", error=NS(type="error", error=NS(type="invalid_request_error",
                                                                            message=str(out)))))
                    elif out == "EXPIRED":
                        yield NS(custom_id=r["custom_id"], result=NS(type="expired"))
                    else:
                        yield NS(custom_id=r["custom_id"], result=NS(type="succeeded", message=_anthropic_msg(out)))

        class Messages:
            batches = Batches()

            def create(self, **params):
                outer.sync_calls.append(params)
                out = outer.reply(params)
                if isinstance(out, Exception):
                    raise out
                return _anthropic_msg(out)

        self.messages = Messages()


class FakeOpenAI:
    def __init__(self, reply=lambda body: "ok"):
        self.uploads, self.batch_args, self.sync_calls, self.reply = [], [], [], reply
        self.files_store = {}
        outer = self

        class Files:
            def create(self, file, purpose):
                name, data = file
                fid = f"file_{len(outer.files_store)}"
                outer.files_store[fid] = data.decode()
                outer.uploads.append({"name": name, "purpose": purpose, "data": data.decode()})
                return NS(id=fid)

            def content(self, fid):
                return NS(text=outer.files_store[fid])

        class Batches:
            def create(self, input_file_id, endpoint, completion_window):
                outer.batch_args.append(dict(input_file_id=input_file_id, endpoint=endpoint,
                                             completion_window=completion_window))
                return NS(id="batch_1", status="validating")

            def retrieve(self, bid):
                lines = [json.loads(l) for l in outer.files_store[outer.batch_args[-1]["input_file_id"]].splitlines()]
                ok, err = [], []
                for l in lines:
                    out = outer.reply(l["body"])
                    if isinstance(out, Exception):
                        err.append({"custom_id": l["custom_id"], "response": {"status_code": 400, "body": {
                            "error": {"message": str(out)}}}, "error": None})
                    else:
                        ok.append({"custom_id": l["custom_id"], "error": None, "response": {"status_code": 200, "body": {
                            "choices": [{"message": {"content": out}, "finish_reason": "stop"}],
                            "usage": {"prompt_tokens": 3, "completion_tokens": 2}}}})
                outer.files_store["out"] = "\n".join(json.dumps(x) for x in ok)
                outer.files_store["err"] = "\n".join(json.dumps(x) for x in err)
                return NS(id=bid, status="completed", output_file_id="out", error_file_id="err" if err else None)

        class Completions:
            def create(self, **body):
                outer.sync_calls.append(body)
                return {"choices": [{"message": {"content": outer.reply(body)}, "finish_reason": "stop"}], "usage": {}}

        self.files, self.batches = Files(), Batches()
        self.chat = NS(completions=Completions())


# -------------------------------------------------------------- payloads


def test_anthropic_payloads():
    p = message_params("claude-opus-5", Request("a", "hello", system="be brief", max_tokens=100, json=True))
    assert p == {"model": "claude-opus-5", "max_tokens": 100, "messages": [{"role": "user", "content": "hello"}],
                 "system": "be brief\n\nReply with a single JSON object and nothing else."}
    assert "temperature" not in p
    assert message_params("m", Request("b", "x", temperature=0.2))["temperature"] == 0.2


def test_anthropic_batch_request_shape(tmp_path):
    sdk = FakeAnthropic(reply=lambda params: params["messages"][0]["content"].upper())
    c = make_client(cfg(tmp_path, "anthropic"), sdk_client=sdk, sleep=NOSLEEP)
    res = c.run([Request("propose:f/1", "abc"), Request("propose:g", "xyz", system="s")])
    (batch,) = sdk.created
    assert [r["custom_id"] for r in batch] == ["r00000", "r00001"]          # API-safe ids, mapped back
    assert batch[1]["params"] == {"model": "claude-opus-5", "max_tokens": 4096, "system": "s",
                                  "messages": [{"role": "user", "content": "xyz"}]}
    assert {k: v.text for k, v in res.items()} == {"propose:f/1": "ABC", "propose:g": "XYZ"}
    assert list(res) == ["propose:f/1", "propose:g"]
    assert res["propose:g"].usage["output_tokens"] == 5


def test_openai_batch_jsonl_shape(tmp_path):
    sdk = FakeOpenAI(reply=lambda body: body["messages"][-1]["content"][::-1])
    c = make_client(cfg(tmp_path, "openai"), sdk_client=sdk, sleep=NOSLEEP)
    res = c.run([Request("x", "abc", json=True), Request("y", "def", temperature=0.0)])
    (up,) = sdk.uploads
    assert up["purpose"] == "batch" and up["name"].endswith(".jsonl")
    lines = [json.loads(l) for l in up["data"].splitlines()]
    assert lines[0] == {"custom_id": "r00000", "method": "POST", "url": "/v1/chat/completions", "body": {
        "model": "gpt-5", "max_completion_tokens": 4096, "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": "Reply with a single JSON object and nothing else."},
                     {"role": "user", "content": "abc"}]}}
    assert lines[1]["body"]["temperature"] == 0.0 and "response_format" not in lines[1]["body"]
    assert sdk.batch_args == [{"input_file_id": "file_0", "endpoint": "/v1/chat/completions", "completion_window": "24h"}]
    assert res["x"].text == "cba" and res["y"].text == "fed"
    assert batch_jsonl("m", [("r0", Request("q", "p"))]).endswith("\n")
    assert chat_body("m", Request("q", "p"))["messages"] == [{"role": "user", "content": "p"}]


def test_sync_mode_both_providers(tmp_path):
    a = FakeAnthropic(reply=lambda p: "A")
    ra = make_client(cfg(tmp_path / "a", "anthropic", batch=False), sdk_client=a).run([Request("1", "q")])
    assert ra["1"].text == "A" and len(a.sync_calls) == 1 and not a.created
    o = FakeOpenAI(reply=lambda b: "O")
    ro = make_client(cfg(tmp_path / "o", "openai", batch=False), sdk_client=o).run([Request("1", "q")])
    assert ro["1"].text == "O" and len(o.sync_calls) == 1 and not o.uploads


# ---------------------------------------------------------- caching etc.


def test_cache_hit_skips_provider(tmp_path):
    sdk = FakeAnthropic(reply=lambda p: "first")
    conf = cfg(tmp_path, "anthropic")
    make_client(conf, sdk_client=sdk, sleep=NOSLEEP).run([Request("a", "same prompt")])
    sdk.reply = lambda p: "second"
    res = make_client(conf, sdk_client=sdk, sleep=NOSLEEP).run([Request("a2", "same prompt"), Request("b", "new")])
    assert len(sdk.created) == 2 and len(sdk.created[1]) == 1       # only the new request was sent
    assert res["a2"].text == "first" and res["a2"].usage.get("cached")
    assert res["b"].text == "second"


def test_recorded_replay_and_manual(tmp_path):
    conf = cfg(tmp_path, "anthropic")
    make_client(conf, sdk_client=FakeAnthropic(reply=lambda p: "recorded!"), sleep=NOSLEEP).run([Request("a", "p")])
    rec = make_client(cfg(tmp_path, "recorded", model="claude-opus-5"))
    (tmp_path / "cache" / "manual").mkdir()
    (tmp_path / "cache" / "manual" / "hand.txt").write_text('{"answer": 42}')
    res = rec.run([Request("again", "p"), Request("hand", "anything"), Request("miss", "unknown")])
    assert res["again"].text == "recorded!" and res["again"].usage["replayed_from"] == "anthropic"
    assert json.loads(res["hand"].text) == {"answer": 42}
    assert res["miss"].text is None and "manual/miss.txt" in res["miss"].error


def test_resume_from_persisted_handle(tmp_path):
    sdk = FakeAnthropic(reply=lambda p: "late", ends_after=3)
    conf = cfg(tmp_path, "anthropic")
    c = make_client(conf, sdk_client=sdk, sleep=NOSLEEP)
    h = c.submit([Request("a", "p1"), Request("b", "p2")])
    saved = json.dumps(h.to_dict())                                  # e.g. written into the migration state
    assert c.poll(json.loads(saved)) == "pending"
    c2 = make_client(conf, sdk_client=sdk, sleep=NOSLEEP)            # a later process
    h2 = c2.resume(json.loads(saved))
    assert c2.wait(h2) == "done"
    assert {k: v.text for k, v in c2.results(h2).items()} == {"a": "late", "b": "late"}


def test_run_without_waiting_reports_pending(tmp_path):
    sdk = FakeAnthropic(ends_after=10)
    c = make_client(cfg(tmp_path, "anthropic", max_wait=0), sdk_client=sdk, sleep=NOSLEEP)
    res = c.run([Request("a", "p")], wait=False)
    assert res["a"].text is None and res["a"].error.startswith("pending")
    assert c.last_handle.batch_id == "msgbatch_1"


def test_per_item_errors_do_not_abort(tmp_path):
    def reply(params):
        content = params["messages"][0]["content"]
        return ValueError("bad item") if content == "bad" else ("EXPIRED" if content == "old" else "fine")
    c = make_client(cfg(tmp_path, "anthropic"), sdk_client=FakeAnthropic(reply=reply), sleep=NOSLEEP)
    res = c.run([Request("1", "good"), Request("2", "bad"), Request("3", "old")])
    assert res["1"].text == "fine"
    assert res["2"].text is None and "invalid_request_error" in res["2"].error
    assert res["3"].text is None and res["3"].error.startswith("expired")
    o = make_client(cfg(tmp_path / "o", "openai"), sdk_client=FakeOpenAI(
        reply=lambda b: ValueError("nope") if b["messages"][-1]["content"] == "bad" else "fine"), sleep=NOSLEEP)
    ro = o.run([Request("1", "good"), Request("2", "bad")])
    assert ro["1"].text == "fine" and ro["2"].error.startswith("HTTP 400")


def test_sync_retry_on_transient_then_error_surface(tmp_path):
    class Overloaded(Exception):
        status_code = 529
    calls = {"n": 0}

    def reply(params):
        calls["n"] += 1
        return Overloaded("busy") if calls["n"] < 3 else "eventually"
    c = make_client(cfg(tmp_path, "anthropic", batch=False), sdk_client=FakeAnthropic(reply=reply), sleep=NOSLEEP)
    assert c.run([Request("a", "p")])["a"].text == "eventually"

    class BadRequest(Exception):
        status_code = 400
    c2 = make_client(cfg(tmp_path / "b", "anthropic", batch=False),
                     sdk_client=FakeAnthropic(reply=lambda p: BadRequest("key sk-ant-SECRET123456 rejected")),
                     sleep=NOSLEEP)
    r = c2.run([Request("a", "p")])["a"]
    assert r.text is None and "BadRequest" in r.error and "SECRET" not in r.error   # never echo keys


def test_refusal_is_an_error(tmp_path):
    sdk = FakeAnthropic()
    sdk.messages.create = lambda **p: NS(content=[], stop_reason="refusal", stop_details=NS(category="cyber"), usage=None)
    r = make_client(cfg(tmp_path, "anthropic", batch=False), sdk_client=sdk).run([Request("a", "p")])["a"]
    assert r.text is None and "refusal" in r.error


def test_fake_provider_batch(tmp_path):
    c = make_client(cfg(tmp_path, "fake"), fn=lambda r: f"echo {r.prompt}", fake_batch=True, sleep=NOSLEEP)
    h = c.submit([Request("a", "1"), Request("b", "2")])
    assert h.batch_id is not None
    c.wait(h)
    assert {k: v.text for k, v in c.results(h).items()} == {"a": "echo 1", "b": "echo 2"}
    with pytest.raises(ValueError):
        c.submit([Request("a", "1"), Request("a", "2")])


def test_load_config_sections_env_and_dotenv(tmp_path, monkeypatch):
    toml = tmp_path / "llm.toml"
    toml.write_text('provider = "openai"\nbatch = false\n[openai]\nmodel = "gpt-x"\n[anthropic]\nmodel = "claude-opus-5"\n')
    monkeypatch.delenv("SEMADAPT_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("SEMADAPT_LLM_MODEL", raising=False)
    c = load_config(str(toml))
    assert (c.provider, c.model, c.api_key_env, c.batch) == ("openai", "gpt-x", "OPENAI_API_KEY", False)
    monkeypatch.setenv("SEMADAPT_LLM_PROVIDER", "anthropic")
    c = load_config(str(toml))
    assert (c.provider, c.model, c.api_key_env) == ("anthropic", "claude-opus-5", "ANTHROPIC_API_KEY")
    from semadapt.llm.config import load_dotenv
    env = tmp_path / ".env"
    env.write_text('# comment\nexport SEMADAPT_TEST_KEY="abc"\nOTHER=1\n')
    monkeypatch.delenv("SEMADAPT_TEST_KEY", raising=False)
    monkeypatch.setenv("OTHER", "kept")
    load_dotenv(env)
    import os
    assert os.environ["SEMADAPT_TEST_KEY"] == "abc" and os.environ["OTHER"] == "kept"
    monkeypatch.delenv("SEMADAPT_TEST_KEY")


def test_default_config_is_offline(monkeypatch, tmp_path):
    monkeypatch.delenv("SEMADAPT_LLM_PROVIDER", raising=False)
    monkeypatch.setenv("SEMADAPT_LLM_CONFIG", str(tmp_path / "missing.toml"))
    from semadapt.llm import config as cfgmod
    monkeypatch.setattr(cfgmod, "ROOT", tmp_path)
    assert load_config().provider == "recorded"
