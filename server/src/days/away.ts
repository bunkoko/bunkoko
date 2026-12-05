// 「家で寝なかった」と印をつけた夜の扱い。分析から外し、部屋の値を空にする。睡眠と体の値は残す。

import type { DayMetrics } from "./compute";

/**
 * 寝る前の値のうち、印のある夜にも残すもの。ここにない項目は、部屋の値として空にする。
 * 部屋の値ではない項目を preBed に足したら、ここにも足す（足さないと、印のある夜に消えてしまう）
 */
const PRE_BED_KEPT = new Set(["start", "end", "heartRateAvg"]);

export function withAwayNight(metrics: DayMetrics): DayMetrics {
  const room = Object.fromEntries(Object.keys(metrics.room).map((key) => [key, null])) as DayMetrics["room"];
  const preBed = Object.fromEntries(
    Object.entries(metrics.preBed).map(([key, value]) => [key, PRE_BED_KEPT.has(key) ? value : null]),
  ) as DayMetrics["preBed"];
  return { ...metrics, quality: { ...metrics.quality, away: true, usable: false, roomCoverage: null }, room, preBed };
}
