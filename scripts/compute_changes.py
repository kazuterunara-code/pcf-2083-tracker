#!/usr/bin/env python3
"""
data/history.json から、2083の売買の変化を機械的に計算して
data/changes.json（機械向け）と data/changes.md（人とClaudeが読む要約）に書くスクリプト。

ねらい：毎朝の売買メモと、毎週土曜の「急な買い増し」の候補探しで、
Claudeが毎回同じ計算をしなくて済むようにする（Claudeは結果を読んで文章とスライドを作るだけ）。

比べ方はすべて「1口あたりの保有株数」（保有株数 ÷ 発行口数）。設定・解約の影響を除くため。

使い方:
    python scripts/compute_changes.py
"""
import json
import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "..", "data")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
JSON_PATH = os.path.join(DATA_DIR, "changes.json")
MD_PATH = os.path.join(DATA_DIR, "changes.md")

# 毎朝の売買メモの基準（今の朝の定期タスクと同じ）
DAILY_CHANGE_THRESHOLD = 0.20  # 1口あたり株数が ±20% 以上動いたものを拾う
DAILY_TOP_N = 5                # 多いときは動きの大きい順に5つまで（要約ファイル）

# 毎週の「急な買い増し」の基準（2026-12-21 の初回で決めたもの）
QUIET_BAND = 0.03          # 直前の「動かない期間」は ±3% 以内
QUIET_MIN_DAYS = 15        # 「数週間以上」＝15営業日（3週間）以上
SURGE_THRESHOLD = 0.15     # 1日に15%を超えて増えた
SURGE_LOOKBACK_DAYS = 5    # 直近5営業日の中で


def per_unit(snapshot, code):
    h = snapshot["holdings"].get(code)
    if not h or not snapshot.get("shares_outstanding"):
        return None
    return h["shares"] / snapshot["shares_outstanding"]


def fmt_date(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if len(d) == 8 else d


def daily_changes(prev, last):
    out = {"new": [], "removed": [], "changed": []}
    for code in sorted(last["holdings"].keys() - prev["holdings"].keys()):
        h = last["holdings"][code]
        out["new"].append({"code": code, "name": h["name"], "weight_pct": round(h["weight_pct"], 2)})
    for code in sorted(prev["holdings"].keys() - last["holdings"].keys()):
        h = prev["holdings"][code]
        out["removed"].append({"code": code, "name": h["name"], "prev_weight_pct": round(h["weight_pct"], 2)})
    for code in sorted(prev["holdings"].keys() & last["holdings"].keys()):
        a, b = per_unit(prev, code), per_unit(last, code)
        if not a or b is None:
            continue
        r = b / a - 1
        if abs(r) >= DAILY_CHANGE_THRESHOLD:
            h = last["holdings"][code]
            out["changed"].append({
                "code": code,
                "name": h["name"],
                "change_pct": round(r * 100, 1),
                "weight_pct": round(h["weight_pct"], 2),
            })
    out["changed"].sort(key=lambda x: abs(x["change_pct"]), reverse=True)
    out["cash_weight_pct"] = {
        "prev": round(prev["cash_weight_pct"], 2),
        "last": round(last["cash_weight_pct"], 2),
    }
    return out


def quiet_days_before(history, code, i):
    """i日目の直前（i-1日目）の値から ±QUIET_BAND 以内に収まっていた日が、さかのぼって何日続いたか。"""
    base = per_unit(history[i - 1], code)
    if not base:
        return 0
    n = 0
    for j in range(i - 2, -1, -1):
        v = per_unit(history[j], code)
        if v is None or abs(v / base - 1) > QUIET_BAND:
            break
        n += 1
    return n + 1  # i-1日目そのものも「動かない期間」に数える


def surge_candidates(history):
    """直前に長く動かず、直近5営業日のどこかで1日に15%超増えた銘柄。"""
    found = {}
    last_i = len(history) - 1
    start = max(1, last_i - SURGE_LOOKBACK_DAYS + 1)
    for i in range(start, last_i + 1):
        prev, cur = history[i - 1], history[i]
        for code in prev["holdings"].keys() & cur["holdings"].keys():
            a, b = per_unit(prev, code), per_unit(cur, code)
            if not a or b is None:
                continue
            r = b / a - 1
            if r <= SURGE_THRESHOLD:
                continue
            q = quiet_days_before(history, code, i)
            if q < QUIET_MIN_DAYS:
                continue
            h = cur["holdings"][code]
            item = {
                "code": code,
                "name": h["name"],
                "surge_date": fmt_date(cur["fund_date"]),
                "surge_pct": round(r * 100, 1),
                "quiet_days": q,
                "shares_before": prev["holdings"][code]["shares"],
                "shares_after": h["shares"],
                "weight_pct_after": round(h["weight_pct"], 2),
                "weight_pct_latest": round(history[-1]["holdings"].get(code, {}).get("weight_pct", 0.0), 2),
            }
            # 同じ銘柄が期間内に2回当たったら、増え方の大きい方を残す
            if code not in found or item["surge_pct"] > found[code]["surge_pct"]:
                found[code] = item
    # 動かなかった期間が長く、増え方の大きいものから
    return sorted(found.values(), key=lambda x: (x["quiet_days"], x["surge_pct"]), reverse=True)


def write_md(result):
    d = result["daily"]
    lines = [
        "# 2083の売買の変化（自動計算）",
        "",
        f"- 最新データの取得日時（UTC）：{result['data_fetched_at']}",
        f"- 比べた日：{result['prev_date']} → {result['latest_date']}（1口あたりの保有株数で比較）",
        "",
        "## 前日比",
    ]
    if not (d["new"] or d["removed"] or d["changed"]):
        lines.append("- 大きな売買の変化なし（新規・除外なし、±20%以上の増減なし）")
    for x in d["new"]:
        lines.append(f"- 新規：{x['code']} {x['name']}（比率 {x['weight_pct']}%）")
    for x in d["removed"]:
        lines.append(f"- 除外：{x['code']} {x['name']}（前日の比率 {x['prev_weight_pct']}%）")
    for x in d["changed"][:DAILY_TOP_N]:
        lines.append(f"- 増減：{x['code']} {x['name']} {x['change_pct']:+.1f}%（比率 {x['weight_pct']}%）")
    if len(d["changed"]) > DAILY_TOP_N:
        lines.append(f"- ほか {len(d['changed']) - DAILY_TOP_N} 銘柄（全件は changes.json）")
    c = d["cash_weight_pct"]
    lines.append(f"- 現金比率：{c['prev']:.2f}% → {c['last']:.2f}%")
    lines += [
        "",
        "## 急な買い増しの候補（直近5営業日）",
        f"基準：直前に±{QUIET_BAND:.0%}以内で{QUIET_MIN_DAYS}営業日以上動かず、そのあと1日に{SURGE_THRESHOLD:.0%}を超えて増えた銘柄",
    ]
    if not result["surge_candidates"]:
        lines.append("- 候補なし")
    for x in result["surge_candidates"]:
        lines.append(
            f"- {x['code']} {x['name']}：{x['surge_date']}に {x['surge_pct']:+.1f}%"
            f"（{x['shares_before']:,.0f}株→{x['shares_after']:,.0f}株、動かなかった期間 {x['quiet_days']}営業日、"
            f"最新の比率 {x['weight_pct_latest']}%）"
        )
    lines.append("")
    with open(MD_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
        history = sorted(json.load(f), key=lambda x: x["fund_date"])
    if len(history) < 2:
        print("[skip] スナップショットが2つ未満のため計算しません")
        return
    prev, last = history[-2], history[-1]
    result = {
        # 計算した時刻ではなく、最新データの取得時刻を書く（データが同じなら結果も同じになり、余計なコミットが出ない）
        "data_fetched_at": last.get("fetched_at", ""),
        "prev_date": fmt_date(prev["fund_date"]),
        "latest_date": fmt_date(last["fund_date"]),
        "rules": {
            "daily_change_threshold_pct": DAILY_CHANGE_THRESHOLD * 100,
            "quiet_band_pct": QUIET_BAND * 100,
            "quiet_min_days": QUIET_MIN_DAYS,
            "surge_threshold_pct": SURGE_THRESHOLD * 100,
            "surge_lookback_days": SURGE_LOOKBACK_DAYS,
        },
        "daily": daily_changes(prev, last),
        "surge_candidates": surge_candidates(history),
    }
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    write_md(result)
    d = result["daily"]
    print(
        f"[changes] {result['prev_date']} -> {result['latest_date']} "
        f"新規={len(d['new'])} 除外={len(d['removed'])} 増減={len(d['changed'])} "
        f"急な買い増し候補={len(result['surge_candidates'])}"
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[error] {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(1)
