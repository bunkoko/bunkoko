"""ClaudeCLILLM に渡す大きさの確かめ（段3-4。設計 §7.2-7）。subprocess は偽物に差し替える。"""

import json
import subprocess

import pytest

from koten.llm import ARG_MAX_BYTES, ARGV_MAX_BYTES, ClaudeCLILLM, LLMError


def test_claude_cli_refuses_too_large_argument(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("呼ばない"))
    with pytest.raises(LLMError, match="大きすぎる") as e:
        ClaudeCLILLM("sonnet").complete("sys", "あ" * 50_000)
    assert "150,000 バイト" in str(e.value) and f"{ARG_MAX_BYTES:,} バイトまで" in str(e.value)


def test_claude_cli_refuses_too_large_total(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("呼ばない"))
    big = "あ" * 39_900  # 1 つは 119,700 バイト（1 つの上限の内側）
    with pytest.raises(LLMError, match="大きすぎる") as e:
        ClaudeCLILLM("sonnet").complete(big, big, {"description": big})
    assert f"合計は {ARGV_MAX_BYTES:,} バイトまで" in str(e.value)


def test_claude_cli_just_under_the_limit_runs(monkeypatch):
    seen = {}

    def run(argv, **kw):
        seen["argv"] = argv
        out = json.dumps({"is_error": False, "result": "ok"})
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    user = "あ" * 39_000  # 117,000 バイト
    assert ClaudeCLILLM("sonnet").complete("sys", user) == "ok"
    assert seen["argv"][-1] == user


def test_claude_cli_oserror_is_llm_error(monkeypatch):
    def boom(*a, **k):
        raise OSError(7, "Argument list too long")

    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(LLMError, match="起動できない") as e:
        ClaudeCLILLM("sonnet").complete("sys", "短い")
    assert "Argument list too long" in str(e.value)


def test_claude_cli_missing_command_still_says_not_found(monkeypatch):
    def missing(argv, **kw):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(LLMError, match="見つかりません"):
        ClaudeCLILLM("sonnet").complete("sys", "短い")


def test_failure_shows_the_result_field_first(monkeypatch):
    out = json.dumps(
        {
            "type": "result",
            "is_error": True,
            "duration_api_ms": 0,
            "result": "Failed to authenticate: this login reached its time limit",
        }
    )
    monkeypatch.setattr(
        subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, out, "")
    )
    with pytest.raises(LLMError) as e:
        ClaudeCLILLM("sonnet").complete("sys", "短い")
    assert "が失敗しました（終了コード 1）：Failed to authenticate" in str(e.value)


def test_failure_without_json_keeps_stderr(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 2, "", "boom")
    )
    with pytest.raises(LLMError, match="終了コード 2）：boom"):
        ClaudeCLILLM("sonnet").complete("sys", "短い")
