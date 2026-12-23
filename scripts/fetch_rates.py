#!/usr/bin/env python3
"""
公的機関が公開している金利を取得し、data/rates.csv（毎日の記録）と
data/rates_latest.md（朝に読む要約）に書くスクリプト。

ねらい：朝の定期タスクで、FedWatchの数字をニュースから探す手間を減らすこと。
CMEのFedWatchそのものは規約で自動取得が禁止されているので使わない。代わりに、
自動取得と再利用が認められている公的データだけで「利下げの目安」を計算する。

取得元（すべて無料・登録不要）：
- ニューヨーク連銀：実効FF金利（EFFR）と誘導目標の範囲
    https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json
    出典表記：Content from the New York Fed subject to the Terms of Use at newyorkfed.org
- 米財務省：国債利回り（Daily Treasury Par Yield Curve Rates）
    https://home.treasury.gov/ の daily_treasury_yield_curve（米国政府の公表データ）
- 日本の財務省：国債金利情報（公共データ利用規約 第1.0版。出典「財務省ウェブサイト」）
    https://www.mof.go.jp/jgbs/reference/interest_rate/jgbcm.csv

VIX・S&P500・ハイイールド債など民間会社のデータは、公開リポに置けないので扱わない。

使い方:
    python scripts/fetch_rates.py            # 取得して data/ に書く
    python scripts/fetch_rates.py --dry-run  # 取得して結果を表示するだけ（PRでの動作確認用）
"""
import csv
import io
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import requests

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "..", "data")
CSV_PATH = os.path.join(DATA_DIR, "rates.csv")
MD_PATH = os.path.join(DATA_DIR, "rates_latest.md")

JST = timezone(timedelta(hours=9))
HEADERS = {"User-Agent": "pcf-2083-tracker rates (GitHub Actions)"}
TIMEOUT = 30

NYFED_EFFR_URL = "https://markets.newyorkfed.org/api/rates/unsecured/effr/last/1.json"
TREASURY_CSV_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/all/{ym}?type=daily_treasury_yield_curve"
    "&field_tdr_date_value_month={ym}&page&_format=csv"
)
MOF_JGB_URL = "https://www.mof.go.jp/jgbs/reference/interest_rate/jgbcm.csv"

# FOMCの予定（FRB公式の予定表 federalreserve.gov/monetarypolicy/fomccalendars.htm、2026-12-23に確認）。
# 決定は2日目。予定は前の会合で確定するので、年に1回は見直す。
FOMC_DECISION_DATES = [
    "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09",
    "2027-07-28", "2027-09-15", "2027-10-27", "2027-11-17",
]

# 利下げの目安で使う短期国債（月数, 列名の候補）
BILLS = [(1, ["1 Mo"]), (2, ["2 Mo"]), (3, ["3 Mo"]), (4, ["4 Mo"]), (6, ["6 Mo"])]

CSV_FIELDS = [
    "record_date",
    "effr_date", "effr", "target_low", "target_high",
    "ust_date", "ust_1m", "ust_2m", "ust_3m", "ust_6m", "ust_1y", "ust_2y", "ust_10y",
    "jgb_date", "jgb_2y", "jgb_5y", "jgb_10y",
    "next_fomc", "bill_used", "cut_prob_est", "ust2y_minus_target_mid",
]


def to_float(s):
    try:
        s = str(s).strip()
        if s in ("", "-", "N/A"):
            return None
        return float(s)
    except (TypeError, ValueError):
        return None


# ---------- 取得と読み取り ----------

def parse_nyfed(js):
    r = js["refRates"][0]
    return {
        "effr_date": r["effectiveDate"],
        "effr": to_float(r.get("percentRate")),
        "target_low": to_float(r.get("targetRateFrom")),
        "target_high": to_float(r.get("targetRateTo")),
    }


def fetch_nyfed():
    resp = requests.get(NYFED_EFFR_URL, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    return parse_nyfed(resp.json())


def parse_treasury_csv(text):
    """財務省（米国）の利回りCSVから、いちばん新しい日の行を返す。"""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    best = None
    for row in rows:
        try:
            d = datetime.strptime(row["Date"].strip(), "%m/%d/%Y").date()
        except (KeyError, ValueError):
            continue
        if best is None or d > best[0]:
            best = (d, row)
    if best is None:
        return None
    d, row = best

    def col(*names):
        for n in names:
            if n in row:
                return to_float(row[n])
        return None

    out = {"ust_date": d.isoformat()}
    for months, names in BILLS:
        out[f"_bill_{months}m"] = col(*names)
    out.update({
        "ust_1m": col("1 Mo"), "ust_2m": col("2 Mo"), "ust_3m": col("3 Mo"),
        "ust_6m": col("6 Mo"), "ust_1y": col("1 Yr"), "ust_2y": col("2 Yr"),
        "ust_10y": col("10 Yr"),
    })
    return out


def fetch_treasury(today):
    # 月初は今月分がまだ空のことがあるので、先月分も見る
    for d in (today, today.replace(day=1) - timedelta(days=1)):
        ym = d.strftime("%Y%m")
        resp = requests.get(TREASURY_CSV_URL.format(ym=ym), headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        got = parse_treasury_csv(resp.text)
        if got:
            return got
    return None


ERA = {"R": 2018, "H": 1988}


def parse_jp_date(s):
    s = s.strip()
    m = re.match(r"^([RH])(\d+)\.(\d+)\.(\d+)$", s)
    if m:
        return date(ERA[m.group(1)] + int(m.group(2)), int(m.group(3)), int(m.group(4)))
    for fmt in ("%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def parse_mof_csv(text):
    """財務省の国債金利情報CSVから、いちばん新しい日の2年・5年・10年を返す。"""
    lines = [l for l in text.splitlines() if l.strip()]
    header_i = next((i for i, l in enumerate(lines) if l.startswith("基準日")), None)
    if header_i is None:
        return None
    header = next(csv.reader([lines[header_i]]))
    best = None
    for row in csv.reader(lines[header_i + 1:]):
        if not row:
            continue
        d = parse_jp_date(row[0])
        if d is None:
            continue
        vals = dict(zip(header, row))
        if best is None or d > best[0]:
            best = (d, vals)
    if best is None:
        return None
    d, vals = best
    return {
        "jgb_date": d.isoformat(),
        "jgb_2y": to_float(vals.get("2年")),
        "jgb_5y": to_float(vals.get("5年")),
        "jgb_10y": to_float(vals.get("10年")),
    }


def fetch_mof():
    resp = requests.get(MOF_JGB_URL, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    return parse_mof_csv(resp.content.decode("cp932", errors="replace"))


# ---------- 利下げの目安 ----------

def next_fomc(after):
    for s in FOMC_DECISION_DATES:
        d = date.fromisoformat(s)
        if d > after:
            return d
    return None


def cut_probability(base_date, effr, bills, meeting):
    """
    次の会合での25bp利下げの「目安」を、短期国債の利回りから逆算する。

    考え方：会合をまたぐ短期国債の利回り ≒ 会合までは今の金利、会合後は新しい金利、の期間の加重平均。
    会合後の金利 = (国債利回り × 全期間 − 今の金利 × 会合までの日数) ÷ 会合後の日数
    目安 = (今の金利 − 会合後の金利) ÷ 0.25 （0〜100%に収める。マイナスなら利上げ寄り）

    補正：会合より前に満期が来る1か月物があれば、その利回りと政策金利の差を「ふだんの差」として足す。
    注意：補正しても差は日々動くので、確率は±40ポイントほどぶれる。CMEのFedWatchとは別物の目安。
    """
    if effr is None or meeting is None:
        return None, None, False
    days_to = (meeting - base_date).days
    # 1か月物が会合より前に満期になるなら、1か月物と政策金利の差は「ふだんの差」とみなして補正に使う
    basis = 0.0
    corrected = False
    y1 = bills.get("_bill_1m")
    if y1 is not None and days_to > 31:
        basis = effr - y1
        corrected = True
    for months, _ in BILLS:
        y = bills.get(f"_bill_{months}m")
        if y is None:
            continue
        total = round(months * 30.4)
        after = total - days_to
        if after < 14:  # 会合後の期間が短すぎると、ぶれが大きくなるので使わない
            continue
        r_after = ((y + basis) * total - effr * days_to) / after
        p = (effr - r_after) / 0.25 * 100
        p = round(max(-100.0, min(100.0, p)), 0) + 0.0  # -0.0 を 0.0 にそろえる
        return p, f"{months}か月", corrected
    return None, None, False


# ---------- 記録 ----------

def load_rows():
    if not os.path.exists(CSV_PATH):
        return []
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_rows(rows):
    with open(CSV_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in CSV_FIELDS})


def fmt(v, suffix="%"):
    return "取得できず" if v in (None, "") else f"{v}{suffix}"


def write_md(rec, errors):
    p = rec.get("cut_prob_est")
    if p in (None, ""):
        prob = "計算できず"
    elif float(p) >= 0:
        prob = f"利下げ寄り {float(p):.0f}%"
    else:
        prob = f"利上げ寄り {abs(float(p)):.0f}%"
    lines = [
        "# 金利の記録（自動取得）",
        "",
        f"- 記録日（日本時間）：{rec['record_date']}",
        "",
        "## 米国",
        f"- 誘導目標：{fmt(rec.get('target_low'), '')}〜{fmt(rec.get('target_high'))}"
        f"／実効FF金利（EFFR）：{fmt(rec.get('effr'))}（{rec.get('effr_date') or '日付なし'}、ニューヨーク連銀）",
        f"- 国債利回り（{rec.get('ust_date') or '日付なし'}、米財務省）：1か月 {fmt(rec.get('ust_1m'))}"
        f"／3か月 {fmt(rec.get('ust_3m'))}／2年 {fmt(rec.get('ust_2y'))}／10年 {fmt(rec.get('ust_10y'))}",
        f"- 2年債 − 誘導目標の中央：{fmt(rec.get('ust2y_minus_target_mid'), 'pt')}（マイナスが大きいほど、先の利下げを見込む動き）",
        "",
        "## 次回FOMCの利下げの目安",
        f"- 次回会合：{rec.get('next_fomc') or '予定なし（予定表の更新が必要）'}（FRB公式の予定表）",
        f"- 目安：{prob}（国債利回りから逆算：{rec.get('bill_used') or '-'}）",
        "- 注意：CMEのFedWatchとは別物。国債と政策金利のふだんの差は1か月物で補正するが（会合が1か月より先のときだけ）、それでも±40ポイントほどぶれる。方向を見る目安として使う。",
        "",
        "## 日本",
        f"- 国債金利（{rec.get('jgb_date') or '日付なし'}、財務省）：2年 {fmt(rec.get('jgb_2y'))}"
        f"／5年 {fmt(rec.get('jgb_5y'))}／10年 {fmt(rec.get('jgb_10y'))}（公表は翌営業日9:30ごろなので、朝は1日前の値）",
        "",
        "## 出典",
        "- Content from the New York Fed subject to the Terms of Use at newyorkfed.org（ニューヨーク連銀はこの記録に責任を負いません）",
        "- U.S. Department of the Treasury, Daily Treasury Par Yield Curve Rates",
        "- 出典：財務省ウェブサイト「国債金利情報」（公共データ利用規約 第1.0版）",
    ]
    if errors:
        lines += ["", "## 取得できなかったもの"] + [f"- {e}" for e in errors]
    lines.append("")
    with open(MD_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    dry_run = "--dry-run" in sys.argv
    today = datetime.now(JST).date()
    rec = {"record_date": today.isoformat()}
    errors = []
    bills = {}

    for name, fn in (("ニューヨーク連銀（EFFR）", fetch_nyfed),
                     ("米財務省（国債利回り）", lambda: fetch_treasury(today)),
                     ("財務省（日本国債）", fetch_mof)):
        try:
            got = fn()
            if not got:
                errors.append(f"{name}：データが空")
                continue
            for k, v in got.items():
                if k.startswith("_bill_"):
                    bills[k] = v
                else:
                    rec[k] = v
        except Exception as e:  # 1つ失敗しても、取れた分は記録する
            errors.append(f"{name}：{type(e).__name__}")
            print(f"[warn] {name}: {type(e).__name__}: {e}", file=sys.stderr)

    if rec.get("target_low") is not None and rec.get("target_high") is not None and rec.get("ust_2y") is not None:
        mid = (rec["target_low"] + rec["target_high"]) / 2
        rec["ust2y_minus_target_mid"] = round(rec["ust_2y"] - mid, 2)

    base = date.fromisoformat(rec["ust_date"]) if rec.get("ust_date") else today
    meeting = next_fomc(base)
    rec["next_fomc"] = meeting.isoformat() if meeting else ""
    p, used, corrected = cut_probability(base, rec.get("effr"), bills, meeting)
    rec["cut_prob_est"] = "" if p is None else p
    rec["bill_used"] = (used + "物・" + ("補正あり" if corrected else "補正なし")) if used else ""

    print(json.dumps(rec, ensure_ascii=False))
    if errors:
        print("[warn] 取得できなかったもの: " + " / ".join(errors), file=sys.stderr)
    if dry_run:
        return
    if len(errors) == 3:
        print("[error] すべての取得に失敗したので、記録を書き換えません", file=sys.stderr)
        sys.exit(1)

    old_rows = load_rows()
    same_day = next((r for r in old_rows if r.get("record_date") == rec["record_date"]), {})
    new_row = {k: ("" if v is None else v) for k, v in rec.items()}
    # 同じ日に2回目の実行で取れなかった値は、1回目の値を残す
    for k in CSV_FIELDS:
        if new_row.get(k, "") == "" and same_day.get(k, "") != "":
            new_row[k] = same_day[k]
    rows = [r for r in old_rows if r.get("record_date") != rec["record_date"]]
    rows.append(new_row)
    rows.sort(key=lambda r: r["record_date"])
    save_rows(rows)
    write_md(new_row, errors)
    print(f"[save] {CSV_PATH} ({len(rows)} 行), {MD_PATH}")


if __name__ == "__main__":
    main()
