"""確かめのページ（src/koten/sources/page.html）を、ブラウザで押して確かめる（m11）。

保存先（window.claude の db）は、ページの中に入れた偽物（FAKE_DB）。Playwright（Chromium）が
無ければ skip する（tests/test_review.py と同じ）。押した結果が上書きし合わないか（I4）・
押したものの開き直し（m6）・つないだ境の印（R44・m9）・リンク（m10）・スマホの幅（I3）を見る。
"""

from __future__ import annotations

import json
import shutil

import pytest

from koten.config import DEFAULT_CONFIG_DIR
from koten.db import AI_CHECKER
from koten.sources.check import build_page, page_items, todo_drafts, with_series_data
from koten.stats.series import read_point_rows
from tests.test_sources import (
    API_META,
    FILE_SERIES,
    FINDING,
    JOINED,
    PAID,
    PRIVATE,
    STAT,
    _prow,
    _sdrafts,
    _srow,
    _write_ledger,
)

# 偽の保存先。cfg：docs（最初からある結果）・hold（最初の結果を届けない）・pending（このスマホの
# まだ送れていない結果）。window.__fake で、ほかの所の書き込み（put・putQuiet）・圏外（offline）・
# 届ける（release）を起こす
FAKE_DB = """
(() => {
  const cfg = __CFG__;
  if (cfg.pending) localStorage.setItem("koten-sources-pending-v1", JSON.stringify(cfg.pending));
  const copy = (x) => JSON.parse(JSON.stringify(x));
  const store = copy(cfg.docs || {});
  const listeners = [];
  let held = !!cfg.hold || !!cfg.cache;
  const snap = (fromCache) => ({
    metadata: fromCache ? { fromCache: true } : undefined,
    docs: Object.keys(store).sort().map((k) => {
    const body = copy(store[k]);
    return { id: k, exists: true, data: () => body };
  }) });
  const fake = window.__fake = {
    store, writes: [], offline: false,
    deliver() { if (held || fake.offline) return; for (const l of listeners) l(snap()); },
    release() { held = false; fake.deliver(); },
    put(doc) { store[doc.k] = copy(doc); fake.deliver(); },
    putQuiet(doc) { store[doc.k] = copy(doc); },
  };
  const db = Object.freeze({
    doc(path) {
      const k = path.replace(/^checks\\//, "");
      return Object.freeze({
        async get() {
          if (fake.offline) throw new Error("offline");
          const body = store[k];
          return { id: k, exists: !!body, data: () => (body ? copy(body) : undefined) };
        },
        async set(data) {
          if (fake.offline) throw new Error("offline");
          fake.writes.push(copy(data));
          store[k] = copy(data);
          fake.deliver();
        },
      });
    },
    collection() {
      return Object.freeze({
        onSnapshot(next) {
          listeners.push(next);
          // 最初の1回はキャッシュの答え
          if (cfg.cache) Promise.resolve().then(() => next(snap(true)));
          else if (!held) Promise.resolve().then(() => next(snap()));
          return () => {};
        },
        async get() { return snap(); },
      });
    },
  });
  window.claude = Object.freeze({ use: async (name) => (name === "db" ? db : null) });
})();
"""


@pytest.fixture(scope="module")
def browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        pytest.skip("Playwright がありません")
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                yield b
            finally:
                b.close()
    except Exception as e:  # ブラウザが起動できない環境
        pytest.skip(f"Playwright（Chromium）が使えません：{e}")


@pytest.fixture
def conf(tmp_path):
    """work_rate（API・2021 年に見出しの言い方が変わり、つないだ境あり）と file_rate（ファイル）の
    台帳。どちらも数がある。"""
    d = tmp_path / "config"
    d.mkdir()
    for name in ("themes.yaml", "blocked_keywords.yaml"):
        shutil.copy(DEFAULT_CONFIG_DIR / name, d / name)
    (d / "stats.csv").write_text("stat_id,theme,label,value,unit,survey,year,url\n", "utf-8")
    meta = tmp_path / "docs" / "estat"
    meta.mkdir(parents=True)
    (meta / "work_rate.json").write_text(json.dumps(API_META, ensure_ascii=False), "utf-8")
    points = [
        _prow(period="2019", value="10"),
        _prow(period="2020", value="11"),
        _prow(period="2021", value="12", src_label="総数"),
        _prow("file_rate", "2019", "5", src_label="計"),
        _prow("file_rate", "2020", "6", src_label="計"),
    ]
    rows = [_srow(JOINED, checked_by=AI_CHECKER, checked_at="2026-11-01"),
            _srow(FILE_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01")]  # fmt: skip
    _write_ledger(d, points, rows)
    return d


# 2つの系列の「のうち、」のあとは同じ言い方（開き直す一覧は ID で見分ける。m6）
WORK = {**JOINED, "label": "東京の人のうち、就業している人の割合"}
FILE = {**FILE_SERIES, "label": "大阪の人のうち、就業している人の割合"}
WIDE = {  # スマホより広い抜き出し（I3）
    "rows": [[f"見出しの長いセル{i}" for i in range(12)], ["計"] + [str(i) for i in range(11)]],
    "hl": [[1, 3]],
    "lab": [[0, 3]],
    "label_rows": [0],
}


def _page(conf, tmp_path, *, stats=(STAT,), findings=(FINDING,), leads=(PRIVATE, PAID),
          series=(WORK, FILE)):  # fmt: skip
    drafts = {**_sdrafts(*series), "stats": list(stats), "findings": list(findings),
              "leads": list(leads)}  # fmt: skip
    data = with_series_data(drafts, conf)
    items = page_items(data, excerpt=lambda d: WIDE)
    out = tmp_path / "page.html"
    out.write_text(build_page(data, items=items), "utf-8")
    return out, {it["id"]: it["k"] for it in items}


def _open(browser, html, cfg=None, **ctx):
    context = browser.new_context(viewport={"width": 390, "height": 844}, **ctx)
    context.route("http*://**", lambda route: route.abort())  # 外には出ない
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(FAKE_DB.replace("__CFG__", json.dumps(cfg or {}, ensure_ascii=False)))
    page.goto(html.as_uri())
    page.errors = errors  # type: ignore[attr-defined]
    return page


def _doc(k, v, at, **kw):
    return {"k": k, "kind": "series", "v": v, "at": at, "note": "", "fix": {}, "trend": False,
            "joins": False, **kw}  # fmt: skip


def _show(page, item_id):
    """一覧（全部押した画面）か「あとで」で、その ID のカードまで進む。"""
    for _ in range(12):
        if f"｜{item_id}" in page.inner_text("#main .kind"):
            return
        page.click("#skip")
    raise AssertionError(f"{item_id} のカードが出ない")


def _stored(page, k):
    return page.evaluate("(k) => window.__fake.store[k] || null", k)


def test_buttons_wait_for_the_first_answer_of_the_store(browser, conf, tmp_path):
    html, _ = _page(conf, tmp_path)
    page = _open(browser, html, {"hold": True})
    page.wait_for_selector("#main .card")
    # 保存先が前に押した結果を返すまでは押せない（古い結果で上書きしない。I4）
    assert page.is_disabled("#yes") and page.is_disabled("#no")
    assert page.inner_text("#save") == "保存先に接続中…"
    assert page.inner_text("#why") == "保存先に接続中…"
    page.evaluate("() => window.__fake.release()")
    page.wait_for_function("() => !document.getElementById('no').disabled")
    assert page.inner_text("#save") == "保存できます"
    assert not page.errors


def test_buttons_stay_closed_on_a_cached_first_answer(browser, conf, tmp_path):  # R2-20
    html, _ = _page(conf, tmp_path)
    page = _open(browser, html, {"cache": True})
    page.wait_for_selector("#main .card")
    page.wait_for_timeout(300)  # キャッシュの答えが届いたあとも、押せない
    assert page.is_disabled("#yes") and page.is_disabled("#no")
    assert page.text_content("#why") == "保存先に接続中…"
    page.evaluate("window.__fake.release()")
    page.wait_for_function("() => !document.getElementById('yes').disabled")
    assert page.inner_text("#save") == "保存できます" and not page.errors


def test_a_fiscal_year_series_trend_tick_says_the_fiscal_year(browser, conf, tmp_path):  # R2-20
    html, _ = _page(conf, tmp_path, series=({**WORK, "period_kind": "年度"}, FILE))
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, "work_rate")
    assert "2019〜2021年度）も確かめた" in page.inner_text("#main")


def test_the_note_by_the_buttons_never_hides_the_card(browser, conf, tmp_path):  # R2-20
    # つないだ境の印の無い系列のカード（ボタンの上に知らせが出て、帯が高くなる）を下まで
    html, _ = _page(conf, tmp_path)
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, "work_rate")
    # 下の余白は ResizeObserver があとから帯の高さに合わせる（重いときは、帯の知らせが出たあとに
    # 余白が伸びる）。だから一度だけ下まで動かして測るのではなく、毎回いちばん下まで動かしてから
    # 測り、最後のカードが帯より上に来るのを待つ（来なければ時間切れで失敗する）
    page.wait_for_function(
        """() => {
          window.scrollTo(0, document.documentElement.scrollHeight);
          const last = [...document.querySelectorAll('#main .state')].pop();
          const bar = document.querySelector('.actions');
          return last.getBoundingClientRect().bottom <= bar.getBoundingClientRect().top;
        }""",
        timeout=5000,
    )


def test_buttons_open_after_ten_seconds_without_an_answer(browser, conf, tmp_path):
    html, _ = _page(conf, tmp_path)
    context = browser.new_context(viewport={"width": 390, "height": 844})
    context.route("http*://**", lambda route: route.abort())
    page = context.new_page()
    page.clock.install()
    page.add_init_script(FAKE_DB.replace("__CFG__", json.dumps({"hold": True})))
    page.goto(html.as_uri())
    page.wait_for_selector("#main .card")
    assert page.is_disabled("#no")
    page.clock.run_for(10_500)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    assert "まだ読めていません" in page.inner_text("#save")


def _pending(page):
    return page.evaluate(
        "() => JSON.parse(localStorage.getItem('koten-sources-pending-v1') || '{}')"
    )


def test_an_older_tap_left_on_the_phone_never_overwrites_a_newer_one(browser, conf, tmp_path):
    html, keys = _page(conf, tmp_path)
    k = keys["work_rate"]
    docs = {x: _doc(x, "ok", 500) for x in keys.values()}  # ほかは全部押してある
    newer = docs[k] = _doc(k, "ng", 2_000, joins=True, note="ほかのスマホ")
    older = _doc(k, "ok", 1_000)  # このスマホに残っていた、送れていない前の結果
    page = _open(browser, html, {"docs": docs, "pending": {k: older}})
    page.wait_for_selector(".reopen button")
    page.wait_for_timeout(300)
    assert _stored(page, k) == newer and page.evaluate("() => window.__fake.writes") == []
    assert k not in _pending(page)
    page.click("text=違う｜work_rate｜")
    assert page.inner_text("#main > p.state >> nth=0").startswith("押した結果：違う")
    assert page.is_checked("#ck-joins")
    assert not page.errors


def test_a_tap_made_offline_never_overwrites_a_newer_tap_from_elsewhere(browser, conf, tmp_path):
    html, keys = _page(conf, tmp_path)
    k = keys["work_rate"]
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, "work_rate")
    page.evaluate("() => { window.__fake.offline = true; }")
    page.click("#yes")  # 圏外で押した（送れずに、このスマホに残る）
    page.wait_for_function("() => document.getElementById('save').textContent.includes('未送信')")
    mine = _pending(page)[k]
    newer = _doc(k, "ng", mine["at"] + 1_000, joins=True, note="ほかのスマホ")
    page.evaluate("(d) => window.__fake.putQuiet(d)", newer)  # そのあいだに、ほかの所で押した
    page.evaluate(
        "() => { window.__fake.offline = false; window.dispatchEvent(new Event('online')); }"
    )
    page.wait_for_function(
        "(k) => !JSON.parse(localStorage.getItem('koten-sources-pending-v1') || '{}')[k]", arg=k
    )
    assert _stored(page, k) == newer and page.evaluate("() => window.__fake.writes") == []
    assert "未送信" not in page.inner_text("#save")
    page.click("#back")
    assert page.inner_text("#main > p.state >> nth=0").startswith("押した結果：違う")
    assert page.is_checked("#ck-joins")


def test_reopen_list_uses_each_kind_s_words_and_ids_and_follows_other_devices(
    browser, conf, tmp_path
):
    html, keys = _page(conf, tmp_path)
    docs = {k: _doc(k, "ok", 1_000 + i) for i, k in enumerate(keys.values())}
    docs[keys["paid-envy"]] = {**docs[keys["paid-envy"]], "v": "ng"}
    docs[keys["work_rate"]] = {**docs[keys["work_rate"]], "joins": True}
    page = _open(browser, html, {"docs": docs})
    page.wait_for_selector(".reopen button")
    names = page.locator(".reopen button").all_inner_texts()
    assert "入れる｜persol_growth｜働く1万人の成長実態調査" in names
    assert "使わない｜paid-envy｜Envy at work" in names
    assert "合っている｜work_rate｜就業している人の割合" in names
    assert "合っている｜file_rate｜就業している人の割合" in names
    # ほかの所で「違う」が押されたら、一覧も変わる
    page.evaluate("(d) => window.__fake.put(d)", _doc(keys["file_rate"], "ng", 9_000))
    page.wait_for_function(
        "() => [...document.querySelectorAll('.reopen button')]"
        ".some((b) => b.textContent === '違う｜file_rate｜就業している人の割合')"
    )
    # 開き直す：つないだ境の印は押したときのまま。「戻る」で一覧に戻り、押し直すと保存される
    page.click("text=合っている｜work_rate｜就業している人の割合")
    assert page.is_checked("#ck-joins") and "｜work_rate" in page.inner_text("#main .kind")
    page.click("#back")
    page.wait_for_selector(".reopen button")
    page.click("text=合っている｜work_rate｜就業している人の割合")
    page.click("#no")
    page.wait_for_function("(k) => window.__fake.store[k].v === 'ng'", arg=keys["work_rate"])
    got = _stored(page, keys["work_rate"])
    assert got["joins"] is True and got["at"] > 1_000
    assert not page.errors


def test_joins_tick_is_saved_and_the_note_by_the_buttons_says_what_no_tick_means(
    browser, conf, tmp_path
):
    html, keys = _page(conf, tmp_path)
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, "work_rate")
    note = "つないだ境のチェックが無いまま「合っている」を押すと、つながずに入ります"
    assert page.inner_text("#why") == note and not page.is_disabled("#yes")  # 止めはしない
    page.check("#ck-joins")
    assert page.inner_text("#why") == ""
    page.click("#yes")
    page.wait_for_function("(k) => !!window.__fake.store[k]", arg=keys["work_rate"])
    got = _stored(page, keys["work_rate"])
    assert (got["v"], got["joins"]) == ("ok", True)
    # 使ったつなぎの無い系列には、その知らせは出ない
    _show(page, "file_rate")
    assert note not in page.inner_text("#why")


def test_every_link_is_https(browser, conf, tmp_path):
    bad = "javascript:alert(1)"
    plain = "http://www.e-stat.go.jp/x"  # http は出さない（R2-20）
    html, _ = _page(
        conf,
        tmp_path,
        stats=({**STAT, "url": plain, "jump": plain},),
        findings=({**FINDING, "doi": "", "url": bad, "jump": bad},),
        leads=({**PRIVATE, "url": bad, "terms_url": bad}, {**PAID, "doi": "", "url": bad}),
        series=({**WORK, "url": bad}, {**FILE, "url": plain}),
    )
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    seen: list[str] = []
    for _ in range(6):
        seen += page.eval_on_selector_all("#main a", "as => as.map((a) => a.getAttribute('href'))")
        page.click("#skip")
    assert seen and all(h.startswith("https://") for h in seen), seen


@pytest.mark.parametrize("size", [(390, 844), (360, 740)])
@pytest.mark.parametrize("mobile", [False, True])
def test_a_wide_excerpt_never_widens_the_phone_page(browser, conf, tmp_path, size, mobile):
    html, _ = _page(conf, tmp_path)
    w, h = size
    ctx = {"viewport": {"width": w, "height": h}}
    if mobile:
        ctx.update(is_mobile=True, has_touch=True, device_scale_factor=3)
    context = browser.new_context(**ctx)
    context.route("http*://**", lambda route: route.abort())
    page = context.new_page()
    page.add_init_script(FAKE_DB.replace("__CFG__", "{}"))
    page.goto(html.as_uri())
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, "file_rate")
    assert page.locator(".excerpt").count() == 1
    width = page.evaluate("() => document.documentElement.scrollWidth")
    assert width <= w, width
    for sel in ("#yes", "#no", "#back", "#skip"):
        box = page.locator(sel).bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= w, (sel, box)
        assert box["y"] + box["height"] <= h, (sel, box)
    # 抜き出しは、自分の枠の中で横に動かす
    inner = page.evaluate(
        "() => { const s = document.querySelector('.excerpt').closest('.scroll');"
        " return [s.scrollWidth, s.clientWidth]; }"
    )
    assert inner[0] > inner[1]


def test_fiscal_year_series_card_says_nendo_in_breaks_and_joins(browser, conf, tmp_path):
    # 年度の系列のカードの区切り・つないだ境は「年度から」（行の「1986年度」とそろえる）
    breaks = [{"before": "2020", "note": "調べ方が変わった"}]
    item = {**WORK, "period_kind": "年度", "breaks": breaks}
    html, _ = _page(conf, tmp_path, stats=(), findings=(), leads=(), series=(item,))
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    text = page.inner_text("#main .card")
    assert "決めた区切り：2020年度から（調べ方が変わった）" in text
    assert "2021年度から：「計」→「総数」" in text
    assert "2020年から" not in text and "2021年から" not in text


def test_a_break_with_a_say_shows_how_it_is_said(browser, conf, tmp_path):
    # 区切りの短い言い方（say。R2-34）は、決めた区切りの注のあとに「言い方「…」」で出る
    breaks = [
        {"before": "2019", "note": "郵送に変わった"},
        {"before": "2020", "note": "設問の形が変わった。", "say": "問いの形が一部変わった"},
    ]
    html, _ = _page(conf, tmp_path, stats=(), findings=(), leads=(),
                    series=({**WORK, "breaks": breaks},))  # fmt: skip
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    assert (
        "決めた区切り：2019年から（郵送に変わった）、"
        "2020年から（設問の形が変わった。言い方「問いの形が一部変わった」）"
    ) in page.inner_text("#main .card")
    assert not page.errors


# --- 回の確かめのページ：この回で読む文（段2） ------------------------------------------

READ_KEYS = ["work_rate@2019~2021", "work_rate@2021"]


def _todo_page(conf, tmp_path, keys, *, unit="人", points=None):
    """work_rate（単位 unit。AI の行）を回で読んだ記号 keys の todo のページと、そのカード。"""
    rows = [_srow({**JOINED, "unit": unit}, checked_by=AI_CHECKER, checked_at="2026-11-01"),
            _srow(FILE_SERIES, checked_by=AI_CHECKER, checked_at="2026-11-01")]  # fmt: skip
    _write_ledger(conf, points or read_point_rows(conf), rows)
    todo = {"episode_id": "E1", "series": ["work_rate"], "keys": {"work_rate": keys}}
    data = todo_drafts(_sdrafts(), todo, conf)
    items = page_items(data)
    out = tmp_path / "todo.html"
    out.write_text(build_page(data, items=items), "utf-8")
    return out, items[0]


def _read_lines(page):
    return page.locator("#main .reads p").all_inner_texts()


def test_a_label_fix_recomputes_the_movement_word(browser, conf, tmp_path):
    html, _ = _todo_page(conf, tmp_path, READ_KEYS)
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, "work_rate")
    assert "この回で読む文（今の値の文と比べる文）" in page.inner_text("#main .card")
    before = _read_lines(page)
    assert before == [
        "就業している人の割合は、2019年の10人から、2021年には12人に上がった（労働力調査）",
        "就業している人の割合は12人（労働力調査、2021年）",
    ]
    page.click("text=言い方を直す")
    page.fill("#in-fix_label", "就業している人の数")
    after = _read_lines(page)
    # 2 つの文とも label が替わり、比べる文は動きの言葉を決め直す（単位「人」は割合でない）
    assert after == [
        "就業している人の数は、2019年の10人から、2021年には12人に増えた（労働力調査）",
        "就業している人の数は12人（労働力調査、2021年）",
    ]
    assert "に上がった（" in before[0] and "に増えた（" in after[0]
    assert not any("上がった" in t for t in after)
    assert not page.errors


def test_a_label_fix_leaves_a_key_it_cannot_read_as_it_is(browser, conf, tmp_path):
    html, item = _todo_page(conf, tmp_path, ["work_rate@2018", "work_rate@2021"])
    page = _open(browser, html)
    page.wait_for_selector("#main .card")
    got = page.evaluate("([it, label]) => seriesLines(it, label)", [item, "就業している人の数"])
    assert got == [
        "（work_rate@2018：2018 の点が無い）",
        "就業している人の数は12人（労働力調査、2021年）",
    ]
    assert not page.errors


def test_a_card_without_read_keys_keeps_the_newest_sentence(browser, conf, tmp_path):
    html, _ = _todo_page(conf, tmp_path, [])
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    assert "台本に入る文（いちばん新しい数）" in page.inner_text("#main .card")
    assert _read_lines(page) == ["就業している人の割合は12人（労働力調査、2021年）"]
    page.click("text=言い方を直す")
    page.fill("#in-fix_label", "就業している人の数")
    assert _read_lines(page) == ["就業している人の数は12人（労働力調査、2021年）"]
    assert not page.errors


# 動きの言葉を決める label（終わりの括弧の注は入れ子も外す・終わりが括弧でないものは外さない）
LABELS = (
    "就業している人の割合",
    "就業している人の数",
    "強い不安がある人の割合（労働安全衛生調査（実態調査））",
    "離職率(推計)（年平均）",
    "（参考）割合の高い人の数",
    "失業率）",
    " 失業率 ",
    "割合（年平均",
)


def test_the_card_and_the_narration_pick_the_same_movement_word(browser, conf, tmp_path):
    # カードで label を直したときの文が、その label で台本が読む文（resolve_key → format_stat。
    # 動きの言葉は move_word）と1字も違わない。上がる・下がる・同じ・今の値の文、割合の単位と
    # そうでない単位（%ポイント・指数も）で見る（P7a）
    from koten.db import connect, load_series
    from koten.script.placeholders import format_stat
    from koten.stats.keys import resolve_key

    keys = ["work_rate@2019~2020", "work_rate@2020~2021", "work_rate@2019~2021", "work_rate@2021"]
    points = [_prow(period="2019", value="10"), _prow(period="2020", value="12"),
              _prow(period="2021", value="10.0", src_label="総数")]  # fmt: skip
    conn = connect(tmp_path / "ssd")
    page = None
    for unit in ("人", "％", "ポイント", "%ポイント", "指数（2020年平均＝100）"):
        html, item = _todo_page(conf, tmp_path, keys, unit=unit, points=points)
        if page is None:
            page = _open(browser, html)
            page.wait_for_selector("#main .card")
        load_series(conn, conf, conf.parent / "docs" / "estat")
        assert [m.get("dir") for m in item["moves"]] == ["up", "down", "same", None]
        for label in LABELS:
            got = page.evaluate("([it, label]) => seriesLines(it, label)", [item, label])
            want = [format_stat({**resolve_key(conn, k)[0], "label": label}) for k in keys]
            assert got == want, (unit, label)
    assert not page.errors


def test_finding_card_shows_the_use_and_the_paid_card_refuses_an_untried_intervention(
    browser, conf, tmp_path
):
    # 研究のカードに研究の種類・手の種類・的と、形式 S の出典の言い方を出す。有料の論文で
    # 「試して確かめた研究」を選べるのは、実験・現場での実験・メタ分析のときだけ（設計 §6.6）
    tried = {**FINDING, "design": "experiment", "use": "intervention", "approach": "mindset",
             "target": "after_work_mind"}  # fmt: skip
    html, _ = _page(conf, tmp_path, stats=(), findings=(tried, {**FINDING, "finding_id": "FN-b"}),
                    leads=(PAID,), series=())  # fmt: skip
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    _show(page, FINDING["finding_id"])
    text = page.inner_text("#main .card")
    assert (
        "研究の種類：試して確かめた研究／手の種類：考え方（マインドセット）／的：after_work_mind"
        in text
    )
    assert "形式 S の出典の言い方：マンチェスター大学が、組に分けて試した実験（2021年）" in text
    _show(page, "FN-b")
    text = page.inner_text("#main .card")
    assert "研究の種類：関係を調べた研究／手の種類：なし／的：なし" in text
    assert "形式 S の出典の言い方：マンチェスター大学の、関係を調べた調査（2021年）" in text
    for _ in range(6):
        if page.inner_text("#main .kind").startswith("有料の論文"):
            break
        page.click("#skip")
    entry = {
        "claim_ja": "人と比べる人ほど、満足しにくい傾向がありました",
        "limits_ja": "一度だけ調べたもので、原因かどうかは分かっていません",
        "population_ja": "アメリカの会社員300人",
        "affiliation_ja": "テスト大学",
    }
    for box, value in entry.items():
        page.fill(f"#in-fix_{box}", value)
    assert page.input_value("#in-fix_use") == "association"  # 選ばなければ関係を調べた研究
    assert page.input_value("#in-fix_approach") == ""
    page.select_option("#in-fix_use", "intervention")
    assert (
        page.inner_text("#why")
        == "試して確かめた研究にできるのは、実験・現場での実験・メタ分析だけ"
    )
    assert page.is_disabled("#yes")
    page.select_option("#in-fix_design", "experiment")
    want = "本文の結果と、取り下げ・訂正の2つにチェックを入れると押せます"
    assert page.inner_text("#why") == want
    assert not page.errors


def test_senjin_card_needs_the_read_tick(browser, conf, tmp_path):
    from tests.test_sources import SENJIN

    drafts = {**_sdrafts(), "senjin": [{**SENJIN, "interp_id": "I-x"}]}
    items = page_items(drafts, renderings={"I-x": "原文の一節"})
    html = tmp_path / "sj.html"
    html.write_text(build_page(drafts, items=items), "utf-8")
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    text = page.inner_text("#main .card")
    assert "先人のやり方｜t_other｜SJ-a" in text
    assert SENJIN["text_ja"] in text and "原文の一節" in text
    assert page.get_attribute("#main a.open", "href") == SENJIN["source_url"]
    assert page.is_disabled("#yes")
    assert page.inner_text("#why") == "出典の本文で確かめたチェックを入れると押せます"
    page.check("#ck-read")
    assert not page.is_disabled("#yes")
    page.click("summary:has-text('言い方を直す')")
    assert page.input_value("#in-fix_text_ja") == SENJIN["text_ja"]
    page.fill("#in-fix_text_ja", "毎晩、一日を振り返って書き留めた")
    page.click("#yes")
    page.wait_for_function(f"() => !!window.__fake.store[{items[0]['k']!r}]")
    doc = _stored(page, items[0]["k"])
    assert doc["v"] == "ok" and doc["read"] is True and doc["kind"] == "senjin"
    assert doc["fix"] == {"text_ja": "毎晩、一日を振り返って書き留めた"}
    assert not page.errors


def test_senjin_card_says_unreadable_when_interp_text_missing(browser, conf, tmp_path):
    from tests.test_sources import SENJIN

    drafts = {**_sdrafts(), "senjin": [{**SENJIN, "interp_id": "I-typo"}]}
    items = page_items(drafts, renderings={})
    assert items[0]["interp_text"] == ""
    html = tmp_path / "sj2.html"
    html.write_text(build_page(drafts, items=items), "utf-8")
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    assert (
        "原文や訳（I-typo）：読めない（renderings.csv に無いか、読み込めない）"
        in page.inner_text("#main .card")
    )
    assert not page.errors


def _short_page(browser, tmp_path, conf_dir, row, name):
    drafts = {**_sdrafts(), "short": [row]}
    items = page_items(drafts, config_dir=conf_dir)
    html = tmp_path / f"{name}.html"
    html.write_text(build_page(drafts, items=items, config_dir=conf_dir), "utf-8")
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    return page, items


def test_short_card_needs_the_compare_tick(browser, tmp_path):
    from tests.short_fixture import make_sconf
    from tests.test_sources import SHORT_FINDING

    page, items = _short_page(browser, tmp_path, make_sconf(tmp_path), SHORT_FINDING, "sh")
    text = page.inner_text("#main .card")
    assert "研究の短い言い方｜finding:FN-x" in text
    assert "元の文：" in text and SHORT_FINDING["say_ja"] in text
    assert page.is_disabled("#yes")
    assert page.inner_text("#why") == "元の文と比べたチェックを入れると押せます"
    page.check("#ck-cmp")
    assert not page.is_disabled("#yes")
    page.click("summary:has-text('言い方を直す')")
    assert page.input_value("#in-fix_say_ja") == SHORT_FINDING["say_ja"]
    page.fill("#in-fix_pop_point_ja", "オランダの働く人86人")
    page.click("#yes")
    page.wait_for_function(f"() => !!window.__fake.store[{items[0]['k']!r}]")
    doc = _stored(page, items[0]["k"])
    assert doc["v"] == "ok" and doc["kind"] == "short" and doc["cmp"] is True
    assert doc["fix"] == {"pop_point_ja": "オランダの働く人86人"}
    assert not page.errors


def test_short_senjin_card_needs_both_ticks_and_opens_the_source(browser, tmp_path):
    from tests.short_fixture import make_sconf
    from tests.test_sources import SHORT_SENJIN

    page, items = _short_page(browser, tmp_path, make_sconf(tmp_path), SHORT_SENJIN, "shj")
    assert page.get_attribute("#main a.open", "href") == SHORT_SENJIN["source_url"]
    assert "第1巻" in page.inner_text("#main .card")
    assert page.is_disabled("#yes")
    page.check("#ck-cmp")
    assert page.is_disabled("#yes")
    assert page.inner_text("#why") == "出典の本文で確かめたチェックを入れると押せます"
    page.check("#ck-read")
    assert not page.is_disabled("#yes")
    page.click("#yes")
    page.wait_for_function(f"() => !!window.__fake.store[{items[0]['k']!r}]")
    doc = _stored(page, items[0]["k"])
    assert doc["cmp"] is True and doc["read"] is True and doc["fix"] == {}
    assert not page.errors


def test_short_proposal_card_shows_the_suggestion_of_the_target_list(browser, tmp_path):
    """提案を短い文に分けた行：元の文は、的の一覧の提案の文（オーナーが確かめた文）。"""
    from tests.short_fixture import PROPOSAL_BASE, PROPOSAL_ROW, make_sconf, write_targets

    conf_dir = make_sconf(tmp_path)
    write_targets(conf_dir)
    row = {"kind": "proposal", "ref_id": "t_x", "say_ja": PROPOSAL_ROW["say_ja"]}
    page, items = _short_page(browser, tmp_path, conf_dir, row, "shp")
    text = page.inner_text("#main .card")
    assert "提案の短い言い方｜proposal:t_x" in text
    assert f"元の文：{PROPOSAL_BASE['text']}" in text and row["say_ja"] in text
    assert page.is_disabled("#yes")
    page.check("#ck-cmp")
    page.click("#yes")
    page.wait_for_function(f"() => !!window.__fake.store[{items[0]['k']!r}]")
    assert _stored(page, items[0]["k"])["v"] == "ok" and not page.errors


def test_reopen_list_shows_what_each_short_card_says(browser, tmp_path):  # M9
    # 押したものを開き直す一覧：短い言い方は ID だけでなく、言い方（昔の人は「どんな人か」）も出す
    from tests.short_fixture import make_sconf
    from tests.test_sources import SHORT_FINDING, SHORT_SENJIN

    conf_dir = make_sconf(tmp_path)
    drafts = {**_sdrafts(), "short": [SHORT_FINDING, SHORT_SENJIN]}
    items = page_items(drafts, config_dir=conf_dir)
    html = tmp_path / "shr.html"
    html.write_text(build_page(drafts, items=items, config_dir=conf_dir), "utf-8")
    docs = {it["k"]: {"k": it["k"], "kind": "short", "v": "ok", "at": 1_000, "note": "",
                      "fix": {}, "cmp": True, "read": True} for it in items}  # fmt: skip
    page = _open(browser, html, {"docs": docs})
    page.wait_for_selector(".reopen button")
    names = page.locator(".reopen button").all_inner_texts()
    assert f"合っている｜finding:FN-x｜{SHORT_FINDING['say_ja']}" in names
    assert f"合っている｜senjin:SJ-x｜{SHORT_SENJIN['who_ja']}" in names
    assert not page.errors


def test_fact_card_needs_the_read_tick_and_ng_needs_none(browser, tmp_path):
    from tests.test_sources_facts import BOOK, FACT

    web = {**BOOK, "kind": "web", "url": "https://www.city.example.jp/x", "title": "市の資料",
           "locator": "生誕の項", "license": "事実のみ"}  # fmt: skip
    drafts = {**_sdrafts(), "facts": [{**FACT, "sources": [BOOK, web]}]}
    items = page_items(drafts)
    html = tmp_path / "fact.html"
    html.write_text(build_page(drafts, items=items), "utf-8")
    page = _open(browser, html)
    page.wait_for_function("() => !document.getElementById('no').disabled")
    text = page.inner_text("#main .card")
    assert "背景の事実｜人物：太宰治｜F-dazai-born" in text
    assert FACT["text_ja"] in text and "どこに書いてあるか：架空書房、12ページ" in text
    assert FACT["check_note"] in text
    assert page.get_attribute("#main a.open", "href") == "https://www.city.example.jp/x"
    assert page.is_disabled("#yes") and not page.is_disabled("#no")
    assert page.inner_text("#why") == "資料を開いて確かめたチェックを入れると押せます"
    page.check("#ck-read")
    assert not page.is_disabled("#yes")
    page.click("#yes")
    k = items[0]["k"]
    page.wait_for_function(f"() => !!window.__fake.store[{k!r}]")
    doc = _stored(page, k)
    assert doc["v"] == "ok" and doc["read"] is True and doc["kind"] == "fact"
    assert not page.errors


# --- あらすじ・人物の状況・的・この回の筋（段3-4 作業 8） ---------------------------------------


def _story_page(browser, tmp_path, **todo):
    from tests.test_sources_story import EMPTY, story_conf, story_todo

    conf_dir = story_conf(tmp_path)
    drafts = todo_drafts(dict(EMPTY), story_todo(**todo), conf_dir)
    items = page_items(drafts)
    html = tmp_path / "story.html"
    html.write_text(build_page(drafts, items=items), "utf-8")
    page = _open(browser, html)
    page.wait_for_function("() => document.getElementById('save').textContent === '保存できます'")
    return page, {it["kind"]: it for it in items}


def test_story_card_shows_sentences_and_ng_needs_a_note(browser, tmp_path):
    from tests.test_sources_story import SENTENCES, SID, SYN_EVIDENCE

    page, items = _story_page(browser, tmp_path)
    text = page.inner_text("#main .card")
    assert f"あらすじ｜夜の机（午）｜{SID}" in text
    for sentence, evidence in zip(SENTENCES, SYN_EVIDENCE, strict=True):
        assert sentence in text and all(e in text for e in evidence)
    assert "長い作品なので、本文を 2 つに区切って、文ごとにその区切りの本文と照らした" in text
    # 「合っている」はそのまま押せる。「違う」はひとことを書くまで押せない
    assert not page.is_disabled("#yes") and page.is_disabled("#no")
    assert page.inner_text("#why") == "違うときは、ひとことを書いてから押す"
    page.fill("#in-note", "主人公は作家ではない")
    assert not page.is_disabled("#no") and page.inner_text("#why") == ""
    page.click("#no")
    k = items["synopsis"]["k"]
    page.wait_for_function(f"() => !!window.__fake.store[{k!r}]")
    doc = _stored(page, k)
    assert (doc["v"], doc["note"], doc["kind"]) == ("ng", "主人公は作家ではない", "synopsis")
    assert not page.errors


def test_scene_target_and_thesis_cards(browser, tmp_path):
    from tests.test_sources_story import EID, QUOTE, SCENE_TEXT, SCID, T_OTHER

    page, items = _story_page(browser, tmp_path)
    page.click("#yes")  # あらすじ
    text = page.inner_text("#main .card")
    assert f"人物の状況｜夜の机｜{SCID}" in text and QUOTE in text and SCENE_TEXT in text
    assert "長い作品なので" not in text
    page.click("#yes")
    text = page.inner_text("#main .card")
    assert "的（回の問い・答え・提案）｜t_other" in text
    assert T_OTHER["answer"] in text and T_OTHER["proposal"]["untested"] in text
    assert "試した研究なし" in text
    assert all(q["first"] in text for q in T_OTHER["questions"])
    # 的の「違う」は、ひとことが無くても押せる（的の一覧を直す）
    assert not page.is_disabled("#no")
    page.click("#yes")
    text = page.inner_text("#main .card")
    assert f"この回の筋｜{EID}" in text
    for label, line in items["thesis"]["lines"]:
        assert f"{label}：{line}" in text
    assert page.is_disabled("#no") and not page.is_disabled("#yes")
    page.click("#yes")
    page.wait_for_selector(".reopen button")
    names = page.locator(".reopen button").all_inner_texts()
    assert f"合っている｜{EID}｜この回の筋" in names
    assert any(n.startswith("合っている｜t_other｜") for n in names)
    assert not page.errors
