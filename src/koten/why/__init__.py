"""「なぜ」の回：直感に反する「なぜ」を、七つの段で話す（2026-12-30 オーナー。docs/why_flow.md）"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

FLOW = "why"


def is_why(plan: Mapping[str, Any] | None) -> bool:
    """「なぜ」の回の企画か。"""
    return (plan or {}).get("flow") == FLOW


def made_from_file(plan: Mapping[str, Any]) -> str:
    """前の流れのコマンドを「なぜ」の回に使ったときの案内。"""
    name = plan["why"]["name"]
    return (
        f"「なぜ」の回の台本は、config/whys/{name}.md から作る"
        f"（ファイルを直して、uv run koten why build --id {name}）"
    )
