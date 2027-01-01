"""「なぜ」の回の、声で読む数（docs/why_flow.md「数の決まり」）。

声では、調査の数を「四割」「四十二パーセント」のように丸めて言う。丸めた言い方は人（Claude）が書くが、
もとの数と合うかは、ここで計算して確かめる。推定も同じで、式と置いた仮定だけを書き、答えの数は
プログラムが出す。

- 式（calc）：[台帳の記号]・ほかの数の鍵・四則・かっこ。数字は単位の換算（12・60・100 など）だけ。
  ほかの数を使いたいときは、置いた仮定（assume）にして、名前と理由を付ける
- 声の言い方（say）：「四割」「四十二パーセント」「半分ほど」「四分の一ほど」「五人に一人ほど」
  「およそ二十分」「七時間」の形（「百人のうち◯人」は使わない。2027-01-01 オーナー）
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

KEY = re.compile(r"[a-z][a-z0-9_]*$")
_LEDGER = re.compile(r"\[([^\[\]]+)\]")
CONVERSIONS = frozenset({10, 12, 24, 60, 100, 1000, 10000})  # 式に書いてよい数（単位の換算）
FIELDS = frozenset({"calc", "assume", "unit", "say", "digits", "why"})

EXACT = Fraction(5, 100)  # 「四割」「二十分」：もとの数との差がここまで
ABOUT = Fraction(12, 100)  # 「およそ」「ほど」「くらい」
UNDER = Fraction(85, 100)  # 「近く」「弱」：もとの数が、言った数のこの割合から、言った数の手前まで
OVER = Fraction(120, 100)  # 「あまり」「強」「以上」：言った数から、この割合まで

_DIGIT = {c: n for n, c in enumerate("〇一二三四五六七八九")}
_SMALL = {"十": 10, "百": 100, "千": 1000}
_NUM = r"(?:[〇一二三四五六七八九十百千万]+|[0-9]+(?:\.[0-9]+)?)"
_ABOUT_HEAD = r"(?P<head>およそ|約)?"
_TAIL = r"(?P<tail>ほど|くらい|ぐらい|近く|あまり|以上|弱|強)?"
_UNITS = "割|パーセント|時間|日分|か月|分|日|年|人|倍|回|通|円|歳"
_PER = re.compile(rf"(?P<of>{_NUM})人(?:に|のうち)(?P<n>{_NUM})人{_TAIL}$")
_HALF = re.compile(rf"{_ABOUT_HEAD}半分{_TAIL}$")
_PART = re.compile(rf"{_ABOUT_HEAD}(?P<of>{_NUM})分の(?P<n>{_NUM}){_TAIL}$")
_PLAIN = re.compile(rf"{_ABOUT_HEAD}(?P<n>{_NUM})(?P<unit>{_UNITS}){_TAIL}$")


class NumberError(ValueError):
    pass


@dataclass(frozen=True)
class Number:
    key: str
    calc: str = ""
    assume: str = ""
    unit: str = ""
    say: str = ""
    digits: int | None = None
    why: str = ""


def kanji_number(text: str) -> Fraction:
    """「二百五十」「五万」「20」を数にする。"""
    if text and text[0].isascii():
        return Fraction(text)
    total = section = digit = 0
    seen = False
    for ch in text:
        if ch in _DIGIT:
            digit, seen = digit * 10 + _DIGIT[ch] if seen else _DIGIT[ch], True
        elif ch in _SMALL:
            section += (digit if seen else 1) * _SMALL[ch]
            digit, seen = 0, False
        elif ch == "万":
            total += (section + digit or 1) * 10000
            section, digit, seen = 0, 0, False
        else:
            raise NumberError(f"数として読めない：{text}")
    return Fraction(total + section + digit)


def read_numbers(raw: Any) -> dict[str, Number]:
    """台本のファイルの numbers。形の問題は NumberError（全部を 1 つの文に）。"""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise NumberError("numbers は「鍵: {calc: …, say: …}」の並びで書く")
    out: dict[str, Number] = {}
    bad: list[str] = []
    for key, row in raw.items():
        if not KEY.match(str(key)):
            bad.append(f"{key}：鍵は英小文字・数字・_ で書く")
            continue
        if not isinstance(row, Mapping) or (extra := set(row) - FIELDS):
            what = "・".join(sorted(map(str, extra))) if isinstance(row, Mapping) else row
            bad.append(f"{key}：使えない欄（{what}）")
            continue
        if ("calc" in row) == ("assume" in row):
            bad.append(f"{key}：calc（式）か assume（置いた仮定）のどちらか一つを書く")
            continue
        if "assume" in row and not str(row.get("why") or "").strip():
            bad.append(f"{key}：置いた仮定には why（なぜその数を置いたか）を書く")
            continue
        out[str(key)] = Number(
            key=str(key),
            calc=str(row.get("calc") or "").strip(),
            assume=str(row.get("assume") if row.get("assume") is not None else "").strip(),
            unit=str(row.get("unit") or "").strip(),
            say=str(row.get("say") or "").strip(),
            digits=row.get("digits"),
            why=str(row.get("why") or "").strip(),
        )
    if bad:
        raise NumberError("／".join(bad))
    return out


def number_row(n: Number) -> dict[str, Any]:
    """企画に残す形（read_numbers で、もとの数に戻る）。"""
    row = {f: getattr(n, f) for f in ("calc", "assume", "unit", "say", "why") if getattr(n, f)}
    return row if n.digits is None else {**row, "digits": n.digits}


def parts(key: str, numbers: Mapping[str, Number], _seen: tuple[str, ...] = ()) -> list[str]:
    """その数と、式でたどった先の数の鍵（出てきた順・重ねない）。"""
    n = numbers.get(key)
    if n is None or key in _seen:
        return []
    out = [key]
    for name in re.findall(r"[a-z][a-z0-9_]*", _LEDGER.sub(" ", n.calc)):
        out += parts(name, numbers, (*_seen, key))
    return list(dict.fromkeys(out))


def ledger_keys(key: str, numbers: Mapping[str, Number]) -> list[str]:
    """その数のもとになる台帳の記号（ほかの数をたどった先も）。"""
    refs = [m.strip() for k in parts(key, numbers) for m in _LEDGER.findall(numbers[k].calc)]
    return list(dict.fromkeys(refs))


def assumptions(key: str, numbers: Mapping[str, Number]) -> list[str]:
    """その数に使った、置いた仮定の鍵（ほかの数をたどった先も）。"""
    return [k for k in parts(key, numbers) if numbers[k].assume]


def _ledger_value(ref: str, stats: Mapping[str, Mapping[str, Any]]) -> Fraction:
    row = stats.get(ref)
    if row is None:
        raise NumberError(f"[{ref}]：この回の統計にない")
    text = str(row.get("value") or "").replace(",", "").strip()
    try:
        return Fraction(Decimal(text))
    except (ArithmeticError, ValueError) as e:
        raise NumberError(f"[{ref}]：1 つの数ではない（{text or '空'}）") from e


def compute(
    key: str,
    numbers: Mapping[str, Number],
    stats: Mapping[str, Mapping[str, Any]],
    _seen: tuple[str, ...] = (),
) -> Fraction:
    """式の答え（丸めない）。"""
    n = numbers.get(key)
    if n is None:
        raise NumberError(f"{key}：numbers に無い")
    if key in _seen:
        raise NumberError(f"{key}：式がひと回りしている")
    if n.assume:
        try:
            return Fraction(n.assume)
        except ValueError as e:
            raise NumberError(f"{key}：assume は数で書く（{n.assume}）") from e
    refs: dict[str, str] = {}

    def swap(m: re.Match) -> str:
        name = f"L{len(refs)}"
        refs[name] = m.group(1).strip()
        return name

    try:
        tree = ast.parse(_LEDGER.sub(swap, n.calc), mode="eval").body
    except SyntaxError as e:
        raise NumberError(f"{key}：式を読めない（{n.calc}）") from e

    def walk(node: ast.AST) -> Fraction:
        if isinstance(node, ast.BinOp):
            a, b = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if isinstance(node.op, ast.Div):
                if b == 0:
                    raise NumberError(f"{key}：0 で割っている")
                return a / b
        if isinstance(node, ast.Name):
            if node.id in refs:
                return _ledger_value(refs[node.id], stats)
            return compute(node.id, numbers, stats, (*_seen, key))
        if isinstance(node, ast.Constant) and node.value in CONVERSIONS:
            return Fraction(node.value)
        if isinstance(node, ast.Constant):
            raise NumberError(
                f"{key}：式の中の {node.value} は、置いた仮定（assume）にして名前を付ける"
            )
        raise NumberError(f"{key}：式で使えるのは四則とかっこだけ（{n.calc}）")

    return walk(tree)


def exact_text(n: Number, value: Fraction) -> str:
    """画面に出す正確な数と単位（「7.0時間」「21分」）。桁は digits。書いていなければ、整数なら
    そのまま、ほかは小数 1 桁。"""
    digits = n.digits if n.digits is not None else (0 if value.denominator == 1 else 1)
    step = Decimal(1).scaleb(-digits)
    exact = Decimal(value.numerator) / Decimal(value.denominator)
    return f"{exact.quantize(step, rounding=ROUND_HALF_UP)}{n.unit}"


def _fits(said: Fraction, value: Fraction, head: str | None, tail: str | None) -> bool:
    if tail in ("近く", "弱"):
        return said * UNDER <= value < said
    if tail in ("あまり", "強"):
        return said < value <= said * OVER
    if tail == "以上":
        return said <= value <= said * OVER
    allowed = ABOUT if head or tail else EXACT
    return abs(value - said) <= said * allowed


def say_problem(say: str, value: Fraction, unit: str) -> str:
    """声の言い方が、もとの数と合わない理由（合えば空）。unit はもとの数の単位（割合は % か空）。"""
    share = value / 100 if unit == "%" else value
    if m := _PER.match(say):
        said = kanji_number(m["n"]) / kanji_number(m["of"])
        if unit not in ("%", ""):
            return f"「{say}」は割合の言い方で、もとの数の単位（{unit}）と合わない"
        ok = _fits(said, share, None, m["tail"])
    elif m := _HALF.match(say) or _PART.match(say):
        if unit not in ("%", ""):
            return f"「{say}」は割合の言い方で、もとの数の単位（{unit}）と合わない"
        said = kanji_number(m["n"]) / kanji_number(m["of"]) if m.re is _PART else Fraction(1, 2)
        ok = _fits(said, share, m["head"], m["tail"])
    elif m := _PLAIN.match(say):
        n, said_unit = kanji_number(m["n"]), m["unit"]
        if said_unit in ("割", "パーセント", "人") and unit in ("%", ""):
            # 「百人に七人ほど」のあとの「四人ほど」は、同じ百人のうちの人数
            said = n / (10 if said_unit == "割" else 100)
            ok = _fits(said, share, m["head"], m["tail"])
        elif said_unit.removesuffix("分") == unit or said_unit == unit:
            ok = _fits(n, value, m["head"], m["tail"])
        else:
            return f"「{say}」が、もとの数の単位（{unit or '割合'}）と合わない"
    else:
        return f"「{say}」は、確かめられる言い方ではない（四割・四分の一・およそ二十分 など）"
    if ok:
        return ""
    exact = Decimal(value.numerator) / Decimal(value.denominator)
    return f"「{say}」が、もとの数（{exact:.4g}{unit}）と合わない"


def say_number(say: str) -> Fraction | None:
    """声の言い方の中の数（plain の言い方と、統計の名前の数を比べるため）。読めなければ None。"""
    m = _PLAIN.match(say)
    return kanji_number(m["n"]) if m else None
