# 家で寝なかった夜を分析から外す Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** アプリで夜に「家で寝ていない」の印をつけ外しでき、印のついた夜を、比べる分析と「いつもの値」から外し、部屋の値を表示にも分析にも使わないようにする。

**Architecture:** 印は新しい記録の種類 `awayNight`（1つの夜に1つ）。サーバーは受け取ると、その夜の日を計算し直す。計算では `quality.away` を立てて `usable` を false にし、部屋の値を空にする。夜の詳細・表・分析・通知は `quality.away` を見て、表示や数え方を変える。アプリはホームと夜の詳細にスイッチを置き、状態は端末の記録を優先して出す。

**Tech Stack:** Cloudflare Workers + D1（TypeScript、vitest）、iPhone アプリ（Swift / SwiftUI、iOS 26、XcodeGen）。

**Spec:** `docs/superpowers/specs/2026-12-05-away-night-design.md`

## Global Constraints
- 記録の形
  - 種類は `awayNight`、中身は `{ "night": "YYYY-MM-DD", "away": true | false }`（この順）。
  - id は `away-<night>`（例: `away-2026-12-05`）。
  - `night` は、1日＝1行の表の日付（起きた日）。
- 印を外すときは、記録を消さない。同じ id を `away: false` で上書きする。端末に古い記録がなくても外せるようにするため（設計書の「決めたこと」も、そう直した）。
- 文言（そのまま使う）

  | 場所 | 文言 |
  |---|---|
  | ホームのスイッチ | `昨夜は家で寝ていない` |
  | 夜の詳細のスイッチ | `この夜は家で寝ていない` |
  | 夜の詳細のスイッチの説明 | `印をつけた夜は、分析から外します。部屋の値も使いません` |
  | 印のついた夜のアプリの表示 | `家以外で寝た夜（分析から外しています）` |
  | 表（`admin days`） | `家以外で寝た夜` |
  | 分析のまとめ | `家以外で寝た N` |
  | 朝の通知 | `家以外で寝た夜として、分析から外しています。` |

- アイコンは、SF Symbols の `suitcase` を使う。
- `ALGO_VERSION` は 6 のままにする。`quality.away` のない古い行は、「印なし」として扱う。
- iOS では新しいファイルを作らない（作ると、利用者が Mac で `xcodegen` を実行し直す必要があるため）。
- 確かめ方
  - サーバー: `cd server && npm test && npm run typecheck`
  - iOS: 単体テストがなく、この環境に Swift もない。push で動く GitHub の Mac でのビルド（`iOS build`）で確かめる。次のコマンドの出力が、その commit で `completed	success` になればよい。
    ```bash
    gh api "repos/bunkoko/bunkoko/actions/runs?branch=claude/relaxed-johnson-8zfxz2&per_page=1" --jq '.workflow_runs[0] | [.head_sha[0:7], .status, .conclusion] | @tsv'
    ```
- commit と push は、ブランチ `claude/relaxed-johnson-8zfxz2` にだけ行う。commit の最後には、次の2行を付ける。
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_011rBm9sSiEd9p1UkgXeNka8
  ```

## Review Focus
1. **印をつけたあとに、Watch の睡眠が遅れて届いた**（12/5 の夜のような場合）
   - 計算し直しても印は残る。睡眠は表示され、部屋の値は空のまま。
   - 計算は毎回、記録から印を読むので、自然にそうなる。Task 2 の1つ目のテストで確かめる。
2. **何日もあとで、印をつけた**
   - 計算し直すのは、印をつけた日ではなく、その夜の日。Task 1 のテストで確かめる。
3. **ある夜の印が、前後の夜に移らない**
   - Task 2 の2つ目のテストで確かめる。
4. **端末に記録が残っていない夜の印を外す**（古い記録が端末から消えた場合や、別の端末でつけた場合）
   - 上書きで外れる。
   - サーバー側は、Task 2 の2つ目のテストで確かめる（`away: false` → 印なし）。
   - アプリ側は、Task 4 の `setAwayNight` が、いつも記録を書く作りにして守る。
5. **この変更より前に計算した行（`quality.away` がない）**
   - 分析・表・アプリで、「印なし」として扱う。
   - Task 3 の分析のテストと、Task 4 の `away: Bool?` で守る。

---

### Task 1: サーバーが `awayNight` の記録を受け取る

**Files:**
- Modify: `server/src/ingest.ts`（`LOG_KINDS`、種類ごとの中身の確かめ、`collectLogDates`）
- Test: `server/test/api-ingest.test.ts`

**Interfaces:**
- Produces: `LOG_KINDS` に `"awayNight"` が入る。保存する `data_json` は `{"night":"2026-12-05","away":true}`。

- [ ] **Step 1: 失敗するテストを書く。** ふり返りのテストの次に、次のテストを足す。

```ts
it("家で寝なかった夜の印は、印をつけた日ではなく、その夜の日を計算待ちに入れる。外すときは away: false で上書きする", async () => {
  // 12/8 に、12/5 の夜に印をつけた
  const away = { id: "away-2026-12-05", kind: "awayNight", occurredAt: Date.parse("2026-12-08T01:00:00Z"), data: { night: "2026-12-05", away: true } };
  const first = await call("POST", "/api/logs/batch", { logs: [away] });
  expect(first.status).toBe(200);
  expect(((await first.json()) as { daysQueued: string[] }).daysQueued).toEqual(["2026-12-05"]);
  expect(rows(`SELECT data_json FROM user_logs`)).toEqual([{ data_json: '{"night":"2026-12-05","away":true}' }]);

  const off = await call("POST", "/api/logs/batch", { logs: [{ ...away, data: { night: "2026-12-05", away: false } }] });
  expect(((await off.json()) as { daysQueued: string[] }).daysQueued).toEqual(["2026-12-05"]);
  expect(rows(`SELECT data_json, deleted FROM user_logs`)).toEqual([{ data_json: '{"night":"2026-12-05","away":false}', deleted: 0 }]);
});
```

あわせて、「種類ごとの中身が正しくなければ 400」のテストを変える。
- `logs` に、次の3件を足す。
  ```ts
  { id: "H", kind: "awayNight", occurredAt: NOW, data: { away: true } },
  { id: "I", kind: "awayNight", occurredAt: NOW, data: { night: "12/05", away: true } },
  { id: "J", kind: "awayNight", occurredAt: NOW, data: { night: "2026-12-05", away: "yes" } },
  ```
- `details` の件数の期待を、8 から 11 に変える。

- [ ] **Step 2: テストが失敗することを確かめる。**
  - Run: `cd server && npx vitest run test/api-ingest.test.ts`
  - Expected: FAIL（`awayNight` が、知らない種類として 400 になる）

- [ ] **Step 3: `server/src/ingest.ts` を直す。**
  - `LOG_KINDS` の最後に、`"awayNight"` を足す。
  - 種類ごとの中身の確かめに、`case "awayNight"` を足す。
    - `night` が `isValidDate` の通る文字列でなければ、`${path}.night` に「YYYY-MM-DD の日付にしてください」を入れる。
    - `away` が真偽値でなければ、`${path}.away` に「true か false にしてください」を入れる。
    - 返す値は `{ night, away }`（この順）。
  - `collectLogDates` で `kind === "awayNight"` のときは、`data.night` が正しい日付なら、その日だけを入れて終える（前後の日は入れない）。

- [ ] **Step 4: テストが通ることを確かめる。**
  - Run: `cd server && npx vitest run test/api-ingest.test.ts && npm run typecheck`
  - Expected: PASS

- [ ] **Step 5: Commit する。**
```bash
git add server/src/ingest.ts server/test/api-ingest.test.ts
git commit -m "Server: accept the mark for a night not slept at home"
```

### Task 2: 計算で、印のついた夜を外し、部屋の値を空にする

**Files:**
- Create: `server/src/days/away.ts`
- Modify: `server/src/days/compute.ts`（`DayMetrics.quality` に `away` を足す。印を問い合わせる。最後に `withAwayNight` を通す）
- Test: `server/test/days.test.ts`。`server/test/query-plans.test.ts` は実行するだけ。

**Interfaces:**
- Consumes: Task 1 の記録の形。
- Produces:
  - `DayMetrics["quality"]` に `away: boolean` が入る。印のない夜は false。
  - `export function withAwayNight(metrics: DayMetrics): DayMetrics`（`away.ts`）。次のように変えた新しい値を返す。ほかの値は、そのまま残す。
    - `quality`: `away` を true、`usable` を false、`roomCoverage` を null にする。
    - `room`: 13項目をすべて null にする。
    - `preBed`: `start`・`end`・`heartRateAvg` 以外の項目を null にする。null にするのは、`temperatureAvg` `lightOnMin` `lightBrightnessAvg` `lightColorTemperatureAvg` `lightsOffAt` `roomLightLevelAvg` `roomBrightMin` `roomDarkAt` `tvOnMin` `windowOpenMin` `windowOpenings` `purifierMin`。

- [ ] **Step 1: 失敗するテストを書く。** `describe("computeDay")` の中に、次の2つを足す。

```ts
it("家で寝なかった印のある夜は、使えない夜にして、部屋の値を空にする。睡眠と体の値は残す", async () => {
  seedNight();
  // 印は、何日かあとにつけてもよい
  insertLog(`away-${D}`, "awayNight", at(addDays(D, 3), "09:00"), { night: D, away: true });
  const metrics = await computeDay(db.d1, "me", D, settings, await loadRoles(db.d1, "me", {}));
  expect(metrics.quality).toMatchObject({ away: true, usable: false, roomCoverage: null, hasSleep: true });
  expect(Object.values(metrics.room).every((value) => value === null)).toBe(true);
  expect(metrics.preBed).toMatchObject({ temperatureAvg: null, lightsOffAt: null, roomLightLevelAvg: null, roomDarkAt: null, windowOpenMin: null });
  expect(metrics.preBed.start).toBe(at(PREV, "21:10"));
  expect(metrics.sleep?.asleepMin).toBe(425);
  expect(metrics.body.hrAvg).toBe(55);
});

it("印は away: false で外れ、前の夜の印は、この夜に移らない", async () => {
  seedNight();
  insertLog(`away-${D}`, "awayNight", at(D, "09:00"), { night: D, away: false });
  insertLog(`away-${PREV}`, "awayNight", at(PREV, "09:00"), { night: PREV, away: true });
  const metrics = await computeDay(db.d1, "me", D, settings, await loadRoles(db.d1, "me", {}));
  expect(metrics.quality).toMatchObject({ away: false, usable: true });
  expect(metrics.room.co2Max).toBe(1200);
});
```

あわせて、`quality` を `toEqual` で比べている今のテスト（128行目・250行目）の期待に、`away: false` を足す。

- [ ] **Step 2: テストが失敗することを確かめる。**
  - Run: `cd server && npx vitest run test/days.test.ts`
  - Expected: FAIL（`away` がない）

- [ ] **Step 3: 直す。**
  1. `away.ts` に `withAwayNight` を書く。
  2. `compute.ts` の `db.batch([...])` に、次の問い合わせを足す。`(userId, date)` を渡す。
     ```sql
     SELECT data_json FROM user_logs INDEXED BY idx_user_logs_kind_time
     WHERE user_id = ?1 AND kind = 'awayNight' AND deleted = 0 AND data_json ->> '$.night' = ?2
     ORDER BY occurred_at DESC LIMIT 1
     ```
     - 行があり、その `data_json` の `away` が `true` なら、印のある夜とする。
     - 記録した時刻では絞らない。何日もあとでつけた印も拾うため。
  3. 今返している値を `const metrics: DayMetrics = { ... }` にして、`quality` に `away: false` を足す。
  4. 最後に、`return away ? withAwayNight(metrics) : metrics;` で返す。

- [ ] **Step 4: テストが通ることを確かめる。**
  - Run: `cd server && npx vitest run test/days.test.ts test/query-plans.test.ts && npm run typecheck`
  - Expected: PASS。`query-plans` も通ること。新しい問い合わせが索引を使っている、という意味になる。

- [ ] **Step 5: Commit する。**
```bash
git add server/src/days/away.ts server/src/days/compute.ts server/test/days.test.ts
git commit -m "Server: leave nights not slept at home out of the analysis and drop their room values"
```

### Task 3: 夜の詳細・表・分析・通知で、印のついた夜を扱う

**Files:**
- Modify: `server/src/read.ts`（`TimelineView` に `away` を足す。`buildTimeline` を直す）
- Modify: `server/scripts/admin.ts`（`formatDay`）
- Modify: `server/scripts/analyze.ts`（`AnalysisDay["metrics"]["quality"]`、`Excluded`、`toNights`、`formatReport` の1行目）
- Modify: `server/src/notify.ts`（`morningReport` の最後の1文）
- Modify: `docs/analysis.md`（7章の表に1行足す）
- Test: `server/test/read.test.ts`、`server/test/scripts.test.ts`、`server/test/analyze.test.ts`、`server/test/notify.test.ts`

**Interfaces:**
- Consumes: Task 2 の `quality.away`
- Produces:
  - `TimelineView.away: boolean`
    - 印のある夜は、`series` の `co2` `temperature` `humidity` `lightLevel` `inBed` `ceilingLight` を、すべて空の配列にする。
    - `events` には、`windowOpen` `windowClose` `doorOpen` `doorClose` を入れない。`lightsOff`・`roomDark` は、Task 2 で値が null になるので、もともと出ない。
  - `Excluded` は `{ away, noSleep, lowData, unusual }` にする。
    - `away` は、`quality.away === true` の行の数。
    - `noSleep` と `lowData` は、印のない行だけで数える。
  - `formatReport` の1行目は次のとおり。
    ```
    対象: ${from}〜${to} の ${n}夜（外した夜: 家以外で寝た ${away}、Watch の睡眠の記録がない ${noSleep}、Watch のデータが少ない ${lowData}、体調がいつもと違う ${unusual}）
    ```
  - `formatDay`: `quality.away` が true なら `家以外で寝た夜` と出す。そうでなければ、今までどおり `使える夜`／`使えない夜`。
  - `morningReport`: 印のある夜は、`Apple Watch のデータが少なめの夜でした。` の代わりに、`家以外で寝た夜として、分析から外しています。` と出す。

- [ ] **Step 1: 失敗するテストを書く。**
  - **`read.test.ts`**（`describe("buildHome / buildTimeline（1晩のデータで）")` の中）
    ```ts
    it("夜の詳細: 家で寝なかった印のある夜は、部屋の値と窓の出来事を出さない", async () => {
      db.sqlite
        .prepare(`INSERT INTO user_logs (user_id, id, kind, occurred_at, data_json, deleted, created_at, updated_at) VALUES ('me', ?, 'awayNight', ?, ?, 0, 0, 0)`)
        .run(`away-${D}`, at(D, "09:00"), JSON.stringify({ night: D, away: true }));
      db.sqlite.prepare(`INSERT INTO day_queue (user_id, date, queued_at) VALUES ('me', ?, 0)`).run(D);
      await processDayQueue(db.d1, "me", settings, at(D, "09:10"));
      const view = await buildTimeline(db.d1, "me", D, settings);
      expect(view?.away).toBe(true);
      expect(view?.sleep?.asleepMin).toBe(425);
      expect(view?.series.co2).toEqual([]);
      expect(view?.series.inBed).toEqual([]);
      expect(view?.events.map((event) => event.kind)).toEqual(["meal", "alcohol", "bath", "charger", "phoneLastUse"]);
    });
    ```
    - 今の「夜の詳細: 寝る前2時間〜…」のテストに、`expect(view?.away).toBe(false);` を足す。
  - **`scripts.test.ts`**（「1日 = 1行の表と機器を…」のテスト）
    ```ts
    expect(formatDay({ date: "2026-12-05", metrics: { sleep: null, quality: { usable: false, away: true }, morning: {}, nextDay: {}, room: {}, preBed: {} } })).toContain("家以外で寝た夜");
    ```
  - **`analyze.test.ts`**
    - `day()` の `values` に `away?: boolean` を足す。`quality` を `{ usable: values.noSleep || values.away ? false : (values.usable ?? true), ...(values.away ? { away: true } : {}) }` にする。印のない行は、古い行と同じく `away` を持たない。
    - 「使えない夜（…）を、わけを分けて数える」のテストを変える。
      - `rows` に、`day("2026-02-07", { away: true })` と `day("2026-02-08", { away: true, noSleep: true })` を足す。
      - 期待を `{ away: 2, noSleep: 2, lowData: 1, unusual: 1 }` にする。
      - まとめの1行目の期待を、次のようにする。
        ```
        対象: 2026-02-01〜2026-02-08 の 2夜（外した夜: 家以外で寝た 2、Watch の睡眠の記録がない 2、Watch のデータが少ない 1、体調がいつもと違う 1）
        ```
  - **`notify.test.ts`**（`describe("morningReport")` の中）
    ```ts
    it("家で寝なかった夜は、データが少ないとは言わず、分析から外したと伝える", () => {
      const report = morningReport(metrics({ room: { co2Max: null, temperatureMin: null, temperatureMax: null }, quality: { usable: false, away: true } }), settings);
      expect(report?.body).toBe("6時間40分眠りました（寝つき12分・中途覚醒1回）。家以外で寝た夜として、分析から外しています。");
    });
    ```

- [ ] **Step 2: テストが失敗することを確かめる。**
  - Run: `cd server && npx vitest run test/read.test.ts test/scripts.test.ts test/analyze.test.ts test/notify.test.ts`
  - Expected: FAIL

- [ ] **Step 3: 直す。**
  - 上の Interfaces のとおりに直す。
  - `buildTimeline` では、読み込んだ `metrics.quality.away === true` を `away` にする。印のある夜は、部屋のセンサーの読み取りと窓・ドアの出来事を作らずに返す。
  - `docs/analysis.md` の7章の表で、「データの質」の行の次に、次の1行を足す。
    ```
    | 家以外で寝た夜 | 利用者が「家で寝ていない」の印をつけた夜は、比較と「いつもの値」の計算から外す。部屋の値は、誰もいない部屋のものなので使わない |
    ```

- [ ] **Step 4: すべてのテストが通ることを確かめる。**
  - Run: `cd server && npm test && npm run typecheck`
  - Expected: PASS

- [ ] **Step 5: Commit する。**
```bash
git add server/src/read.ts server/scripts/admin.ts server/scripts/analyze.ts server/src/notify.ts docs/analysis.md server/test/read.test.ts server/test/scripts.test.ts server/test/analyze.test.ts server/test/notify.test.ts
git commit -m "Server: show and count nights not slept at home in the night view, table, analysis and morning report"
```

### Task 4: アプリで印をつけ外しし、印のついた夜を表示する

**Files:**
- Modify: `ios/App/Sync/LogStore.swift`（`LogKind` に `awayNight`）
- Modify: `ios/App/Networking/Models.swift`（`LogData`、`QualityMetrics`、`TimelineResponse`）
- Modify: `ios/App/Sync/Recorder.swift`
- Modify: `ios/App/Views/CheckinViews.swift`（`AwayNightToggle` を足す）
- Modify: `ios/App/Views/HomeView.swift`（朝のセクション、`LastNightSection`）
- Modify: `ios/App/Views/NightViews.swift`（`NightRow`、`NightDetailView`、`DaySummarySections`）

**Interfaces:**
- Consumes: Task 1 の記録の形。Task 3 の `TimelineView.away`。Task 2 の `quality.away`。
- Produces:
  - `LogKind.awayNight`
  - `LogData.night: String?`、`LogData.away: Bool?`
  - `QualityMetrics.away: Bool?`、`TimelineResponse.away: Bool?`
  - `Recorder.awayID(night: String) -> String`。`"away-\(night)"` を返す。
  - `Recorder.setAwayNight(night: String, away: Bool) async`
    - `LogStore.shared.add(.awayNight, data: LogData(night: night, away: away), id: awayID(night: night))` のあと、`sendSoon()` を呼ぶ。
    - 外すときも同じく書く。消さない。
  - `Recorder.isAwayNight(night: String, server: Bool?) async -> Bool`。端末の記録の `away` を優先し、なければ `server ?? false` を返す。
  - `struct AwayNightToggle: View`（`CheckinViews.swift`）
    - `init(title: String, night: String, isAway: Binding<Bool>)`
    - 切り替えたら、`isAway` を変え、`Recorder.setAwayNight(night:away:)` を呼ぶ。

- [ ] **Step 1: 記録と値の形を足す。**
  - `LogKind`、`LogData`、`QualityMetrics`、`TimelineResponse` に足す。
  - `Recorder` に、上の3つを足す。

- [ ] **Step 2: `AwayNightToggle` を足す。**
  - `Toggle(title, isOn: Binding(get:set:))` で作る。
  - 画面を開いたときに状態を読み込んでも、記録しないようにする。記録するのは、利用者が切り替えたときだけ。

- [ ] **Step 3: ホームを直す。**
  - `@State private var awayLastNight = false` を足す。
  - `load()` で `home` を読んだあとに、次のように入れる。
    ```swift
    awayLastNight = await Recorder.isAwayNight(night: today, server: home?.lastNight?.date == today ? home?.lastNight?.metrics.quality?.away : nil)
    ```
  - 朝のセクションの `FeelingPicker` の下に、`AwayNightToggle(title: "昨夜は家で寝ていない", night: Fmt.dateString(now), isAway: $awayLastNight)` を置く。
  - `LastNightSection` に `away: Bool` を足す。
    - ホームからは、`(awayLastNight && night.date == Fmt.dateString(now)) || night.metrics.quality?.away == true` を渡す。
    - `away` のときは、CO2・室温の行を出さない。
    - かわりに `Label("家以外で寝た夜（分析から外しています）", systemImage: "suitcase")` を出す。このときは、「Apple Watch のデータが少なめ」の表示は出さない。

- [ ] **Step 4: 夜の画面を直す。**
  - **`NightRow`**: `quality?.away == true` の夜は、次のようにする。
    - `applewatch.slash` の代わりに、`suitcase` のアイコンを出す。
    - CO2・室温の行を出さない。
  - **`NightDetailView`**
    - `@State private var away = false` を足す。
    - 時系列を読んだあとに、`away = await Recorder.isAwayNight(night: date, server: day?.metrics.quality?.away ?? timeline?.away)` とする。
    - いちばん上に、次のセクションを置く。
      ```swift
      Section { AwayNightToggle(title: "この夜は家で寝ていない", night: date, isAway: $away) } footer: { Text("印をつけた夜は、分析から外します。部屋の値も使いません") }
      ```
    - `away` のときは、「部屋」のセクションを出さない。
    - `DaySummarySections(day:away:)` を渡す。
  - **`DaySummarySections`**: `away` のときは、「寝る前（2時間）」のセクションを出さない。

- [ ] **Step 5: Commit して push し、GitHub の Mac でのビルドを確かめる。**
```bash
git add ios/App/Sync/LogStore.swift ios/App/Networking/Models.swift ios/App/Sync/Recorder.swift ios/App/Views/CheckinViews.swift ios/App/Views/HomeView.swift ios/App/Views/NightViews.swift
git commit -m "iOS: mark a night as not slept at home from Home and the night screen"
git push -u origin claude/relaxed-johnson-8zfxz2
```
  - Global Constraints の `gh api` のコマンドで、この commit の `iOS build` が `completed	success` になることを確かめる。
  - 失敗したら、`gh api repos/bunkoko/bunkoko/actions/runs/<id>/jobs` でエラーを読んで直し、もう一度 push する。

### Task 5: 反映して、12/5 の夜に印をつける

- [ ] **Step 1: 利用者が Mac で反映する。**
  - `cd ~/Developer/bunkoko && git pull`
  - `cd server && npm run deploy`
  - Xcode で ▶ を押す。新しいファイルはないので、`xcodegen` はいらない。
- [ ] **Step 2: 利用者が、アプリで印をつける。**
  - 「夜」のタブで 12/5 を開き、「この夜は家で寝ていない」をオンにする。
- [ ] **Step 3: Claude が確かめる。**
  - 5分ほどあとに、`/ai/days?from=2026-12-05&to=2026-12-05` を読む。
  - 次のようになっていればよい。
    - `quality.away` が true
    - `quality.usable` が false
    - `room.co2Max` が null
  - `admin days` の 12/5 の行に `家以外で寝た夜` と出ることも確かめる。
