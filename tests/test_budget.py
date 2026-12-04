import pytest

from dual_agent.config import Settings
from dual_agent.llm import BudgetExceeded, CostTracker, parse_json_content


def settings(budget: float = 3.0) -> Settings:
    return Settings(
        api_key="not-used",
        model="deepseek-flash",
        base_url="https://api.deepseek.com",
        budget_cny=budget,
        input_cny_per_mtok=2.0,
        output_cny_per_mtok=8.0,
        timeout_seconds=10.0,
    )


def test_budget_guard_rejects_oversized_request() -> None:
    tracker = CostTracker(settings(budget=0.000001))
    with pytest.raises(BudgetExceeded):
        tracker.ensure_budget(prompt_characters=10_000, max_completion_tokens=10_000)


def test_json_parser_accepts_fenced_and_wrapped_content() -> None:
    assert parse_json_content('```json\n{"ok": true}\n```') == {"ok": True}
    assert parse_json_content('result: {"ok": true}') == {"ok": True}
