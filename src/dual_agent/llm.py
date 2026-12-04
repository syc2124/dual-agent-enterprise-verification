from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Protocol

from .config import Settings
from .models import LLMCallRecord


class LLMError(RuntimeError):
    pass


class BudgetExceeded(LLMError):
    pass


class JSONChatClient(Protocol):
    model: str

    def chat_json(self, *, agent: str, system: str, user: str,
                  max_tokens: int = 4000) -> dict[str, Any]: ...


class CostTracker:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.records: list[LLMCallRecord] = []

    @property
    def spent_cny(self) -> float:
        return sum(record.estimate_cost_cny for record in self.records)

    def estimate_request(self, prompt_characters: int, max_completion_tokens: int) -> float:
        # Deliberately conservative for mixed Chinese and JSON prompts.
        prompt_tokens = max(1, prompt_characters)
        input_cost = prompt_tokens * self.settings.input_cny_per_mtok / 1_000_000
        output_cost = max_completion_tokens * self.settings.output_cny_per_mtok / 1_000_000
        return input_cost + output_cost

    def ensure_budget(self, prompt_characters: int, max_completion_tokens: int) -> None:
        estimate = self.estimate_request(prompt_characters, max_completion_tokens)
        if self.spent_cny + estimate > self.settings.budget_cny:
            raise BudgetExceeded(
                f"Budget guard stopped the request: spent={self.spent_cny:.4f} CNY, "
                f"next_estimate={estimate:.4f} CNY, cap={self.settings.budget_cny:.2f} CNY"
            )

    def record(self, *, agent: str, model: str, usage: dict[str, Any],
               elapsed_seconds: float, started_at: datetime) -> LLMCallRecord:
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        cost = (
            prompt_tokens * self.settings.input_cny_per_mtok
            + completion_tokens * self.settings.output_cny_per_mtok
        ) / 1_000_000
        record = LLMCallRecord(
            agent=agent,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=int(usage.get("total_tokens", prompt_tokens + completion_tokens)),
            estimate_cost_cny=round(cost, 8),
            started_at=started_at,
            elapsed_seconds=round(elapsed_seconds, 4),
        )
        self.records.append(record)
        if self.spent_cny > self.settings.budget_cny:
            raise BudgetExceeded(
                f"Actual spend {self.spent_cny:.4f} CNY exceeded cap {self.settings.budget_cny:.2f} CNY"
            )
        return record


class DeepSeekClient:
    def __init__(self, settings: Settings, tracker: CostTracker):
        if not settings.api_key:
            raise LLMError("DEEPSEEK_API_KEY is not set")
        self.settings = settings
        self.tracker = tracker
        self.model = settings.model

    def chat_json(self, *, agent: str, system: str, user: str,
                  max_tokens: int = 4000) -> dict[str, Any]:
        prompt_characters = len(system) + len(user)
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        last_error: LLMError | None = None
        for attempt in range(2):
            body, elapsed, started_at = self._post(payload, prompt_characters, max_tokens)
            try:
                response_data = json.loads(body)
                content = response_data["choices"][0]["message"]["content"]
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                last_error = LLMError("DeepSeek response envelope was invalid")
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise last_error from exc
            usage = response_data.get("usage") or {}
            self.tracker.record(
                agent=agent,
                model=self.model,
                usage=usage,
                elapsed_seconds=elapsed,
                started_at=started_at,
            )
            try:
                return parse_json_content(content)
            except LLMError as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise
        raise last_error or LLMError("DeepSeek request failed")

    def _post(self, payload: dict[str, Any], prompt_characters: int,
              max_tokens: int) -> tuple[str, float, datetime]:
        body = ""
        elapsed = 0.0
        started_at = datetime.now().astimezone()
        for attempt in range(2):
            self.tracker.ensure_budget(prompt_characters, max_tokens)
            request = urllib.request.Request(
                f"{self.settings.base_url}/chat/completions",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {self.settings.api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            started_at = datetime.now().astimezone()
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(request, timeout=self.settings.timeout_seconds) as response:
                    body = response.read().decode("utf-8")
                elapsed = time.perf_counter() - started
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                if attempt == 0 and (exc.code == 429 or exc.code >= 500):
                    time.sleep(2)
                    continue
                raise LLMError(f"DeepSeek HTTP {exc.code}: {detail[:1200]}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionResetError) as exc:
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise LLMError(f"DeepSeek network error after retry: {exc}") from exc
        return body, elapsed, started_at


def parse_json_content(content: str) -> dict[str, Any]:
    text = (content or "").strip()
    if not text:
        raise LLMError("DeepSeek returned empty JSON content")
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("DeepSeek response did not contain a JSON object")
        try:
            result = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"DeepSeek JSON parse error: {exc}") from exc
    if not isinstance(result, dict):
        raise LLMError("DeepSeek response JSON must be an object")
    return result
