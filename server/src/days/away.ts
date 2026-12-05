// 「家で寝なかった」と印をつけた夜の扱い。分析から外し、部屋の値を空にする。睡眠と体の値は残す。

import type { DayMetrics } from "./compute";

const PRE_BED_KEPT = new Set(["start", "end", "heartRateAvg"]);

export function withAwayNight(metrics: DayMetrics): DayMetrics {
  const room = Object.fromEntries(Object.keys(metrics.room).map((key) => [key, null])) as DayMetrics["room"];
  const preBed = Object.fromEntries(
    Object.entries(metrics.preBed).map(([key, value]) => [key, PRE_BED_KEPT.has(key) ? value : null]),
  ) as DayMetrics["preBed"];
  return { ...metrics, quality: { ...metrics.quality, away: true, usable: false, roomCoverage: null }, room, preBed };
}
