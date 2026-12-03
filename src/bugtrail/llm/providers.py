"""LLM providers behind one call: `JsonLLM.ask(system, user, schema) -> (dict, Usage)`.

Default backend: local Ollama through LangChain's `ChatOllama` (0 €). Output is constrained
by a JSON schema and capped in tokens: on a 4 GB GPU qwen3:4b writes ~5 tokens/s, so every
answer is a short list of names or candidate numbers.

Paid backends (Anthropic, Gemini) are not implemented in this phase: the project rules allow
local models only. `BudgetGuard` still wraps every call, so a paid backend added later is
capped (1 € for the whole project) from its first call.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any

from bugtrail.llm.budget import BudgetGuard

AGENT_MODEL = os.environ.get("BUGTRAIL_AGENT_MODEL", "qwen3:8b")
DEV_MODEL = os.environ.get("BUGTRAIL_DEV_MODEL", "qwen3:4b")
NUM_CTX = 4096  # 8k pushes qwen3:4b's KV cache off the 4 GB GPU (3 tok/s instead of 5-6)
NUM_PREDICT = 200


@dataclass
class Usage:
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    eur: float = 0.0

    def add(self, o: Usage) -> None:
        self.tokens_in += o.tokens_in
        self.tokens_out += o.tokens_out
        self.seconds += o.seconds
        self.eur += o.eur


class JsonLLM:
    def __init__(
        self,
        model: str = DEV_MODEL,
        think: bool = False,
        num_ctx: int = NUM_CTX,
        num_predict: int = NUM_PREDICT,
        guard: BudgetGuard | None = None,
    ) -> None:
        self.model, self.think = model, think
        self.num_ctx, self.num_predict = num_ctx, num_predict
        self.guard = guard or BudgetGuard()
        self.provider = "ollama"

    def _chat(self, schema: dict[str, Any]):  # noqa: ANN202
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=self.model,
            format=schema,
            reasoning=self.think,
            temperature=0,
            seed=0,
            num_ctx=self.num_ctx,
            # thinking tokens count against num_predict: give them room when think is on
            num_predict=self.num_predict * (6 if self.think else 1),
        )

    async def ask(
        self, system: str, user: str, schema: dict[str, Any]
    ) -> tuple[dict[str, Any], Usage]:
        self.guard.check(0.0)  # local: 0 €, but a paid backend would be checked here
        t = time.perf_counter()
        msg = await self._chat(schema).ainvoke([("system", system), ("human", user)])
        u = msg.usage_metadata or {}
        usage = Usage(
            int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), time.perf_counter() - t
        )
        try:
            data = json.loads(msg.content if isinstance(msg.content, str) else "")
        except json.JSONDecodeError:
            data = {}  # truncated by num_predict: treated as "no answer"
        return (data if isinstance(data, dict) else {}), usage
