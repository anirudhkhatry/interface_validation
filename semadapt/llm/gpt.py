"""The OpenAI model both pipeline stages call (semadapt/mtypes/c_to_rust/run.py, counterfactual_tests/run.py),
its price, and the API key from /nas/secrets.env."""
from __future__ import annotations

import json
import os
from pathlib import Path

MODEL = "gpt-6.1-sol"
PRICE = (2.0, 10.0)          # $ per 1M input / output tokens (standard API; prompts < 272K)
SECRETS = Path("/nas/secrets.env")


def key_from_secrets():
    """OPENAI_API_KEY from /nas/secrets.env ("openai-key") into this process's environment only,
    unless it is already set."""
    if os.environ.get("OPENAI_API_KEY"):
        return
    d = json.loads(SECRETS.read_text())
    os.environ["OPENAI_API_KEY"] = d["openai-key"]


def cost(usage: dict) -> float:
    return (usage.get("prompt_tokens", 0) * PRICE[0] + usage.get("completion_tokens", 0) * PRICE[1]) / 1e6
