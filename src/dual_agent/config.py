from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_key: str | None
    model: str
    base_url: str
    budget_cny: float
    input_cny_per_mtok: float
    output_cny_per_mtok: float
    timeout_seconds: float

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            api_key=os.getenv("DEEPSEEK_API_KEY"),
            model=os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/"),
            budget_cny=float(os.getenv("DEEPSEEK_BUDGET_CNY", "3.0")),
            input_cny_per_mtok=float(os.getenv("DEEPSEEK_INPUT_CNY_PER_MTOK", "2.0")),
            output_cny_per_mtok=float(os.getenv("DEEPSEEK_OUTPUT_CNY_PER_MTOK", "8.0")),
            timeout_seconds=float(os.getenv("DEEPSEEK_TIMEOUT_SECONDS", "60")),
        )
