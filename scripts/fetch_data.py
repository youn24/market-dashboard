#!/usr/bin/env python3
"""相場ダッシュボード用データ取得スクリプト（APIキー不要・標準ライブラリのみ）

各データ源を取得して site/data/data.json に書き出す。
GitHub Pages は静的配信なので、ブラウザから直接取得せず、このスクリプトが
GitHub Actions 上で定期実行されて data.json を更新する想定。

使い方:
  python3 scripts/fetch_data.py            # 更新判定ロジックに従って必要なグループだけ更新
  python3 scripts/fetch_data.py --force    # 全グループを強制更新（手動実行・初回用）
  python3 scripts/fetch_data.py --dry-plan # 何を更新するかだけ表示

データ源（シビル決定 2026-12-16: Yahoo!ファイナンスと CNN の非公式エンドポイントは使わない）:
  - ドル円 DEXJPUS / WTI原油 DCOILWTICO / 米10年債利回り DGS10 : FRED（セントルイス連銀）CSV、日次
  - ビットコイン : CoinGecko 無料API
  - 暗号資産 恐怖・強欲指数 : alternative.me
  - FOMC確率 : Kalshi / Polymarket
  - VIX・S&P500・NASDAQ・日経平均先物・金・日経平均・日経VI・CNN恐怖指数 : 数値は載せずリンクのみ

更新間隔:
  - FRED（日次データ）: 1日3回（07:00 / 12:00 / 18:00 JST 以降の最初の実行）
  - CoinGecko（BTC）: 30分おき（無料枠に余裕を持たせる）
  - 予測市場（Kalshi・Polymarket）: 30分おき
  - 暗号資産 恐怖・強欲指数: 1日2回（07:00 と 18:00 JST）
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "site", "data", "data.json")
SOZAI_DIR = os.environ.get("SOZAI_DIR", os.path.join(ROOT, "data", "sozai"))  # 環境変数で上書き可
SOZAI_SNAPSHOT = os.path.join(ROOT, "data", "sozai")

CHROME_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# ---------------------------------------------------------------- utilities

def now_jst() -> datetime:
    return datetime.now(JST)

def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(JST).isoformat(timespec="seconds") if dt else None

def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=JST)
    except ValueError:
        return None

def http_get(url: str, headers: dict | None = None, timeout: int = 20, retries: int = 2) -> bytes:
    h = {"Accept": "application/json, text/plain, */*", "Accept-Encoding": "gzip, deflate"}
    h.update(headers or {})
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    body = gzip.decompress(body)
                elif enc == "deflate":
                    body = zlib.decompress(body)
                return body
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504) and i < retries:
                time.sleep(2 * (i + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            if i < retries:
                time.sleep(2 * (i + 1))
                continue
            raise
    raise last  # pragma: no cover

def get_json(url: str, headers: dict | None = None):
    return json.loads(http_get(url, headers).decode("utf-8"))

def fnum(x):
    try:
        return None if x is None or x == "" else float(x)
    except (TypeError, ValueError):
        return None

# ---------------------------------------------------------------- FRED（日次）

FRED_ITEMS = [
    # id, series, 表示名, 小数桁, 単位, 変化の単位
    ("usdjpy", "DEXJPUS", "ドル円", 2, "円", "円"),
    ("wti", "DCOILWTICO", "WTI原油（スポット）", 2, "ドル", "ドル"),
    ("us10y", "DGS10", "米10年債利回り", 2, "%", "pt"),
]

def fred_csv(series: str) -> str:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"
    # 注: ブラウザ風UAだと応答が返らない（HTTP/2 INTERNAL_ERROR / タイムアウト）ため UA を付けない
    errs = []
    for headers in ({}, {"User-Agent": "market-dashboard/0.2 (python urllib)"}):
        try:
            return http_get(url, headers, timeout=45, retries=1).decode("utf-8")
        except Exception as e:
            errs.append(f"{type(e).__name__} {getattr(e, 'code', '')}")
    raise RuntimeError("; ".join(errs))

def fetch_fred_item(item, fetched: datetime) -> dict:
    fid, series, name, digits, unit, dunit = item
    base = {"id": fid, "series": series, "name": name, "digits": digits, "unit": unit, "delta_unit": dunit,
            "source_name": "FRED（セントルイス連銀）",
            "source_url": f"https://fred.stlouisfed.org/series/{series}", "frequency": "daily"}
    try:
        text = fred_csv(series)
    except Exception as e:
        return {**base, "status": "unconfirmed", "error": str(e)[:300], "attempted_at": iso(fetched)}
    rows = []
    for line in text.strip().splitlines()[1:]:
        parts = line.split(",")
        if len(parts) < 2:
            continue
        v = fnum(parts[1].strip())  # 欠損は "." → None
        if v is None:
            continue
        rows.append((parts[0].strip(), v))
    if not rows:
        return {**base, "status": "unconfirmed", "error": "no observations", "attempted_at": iso(fetched)}
    date, val = rows[-1]
    prev_date, prev = rows[-2] if len(rows) > 1 else (None, None)
    obs = datetime.strptime(date, "%Y-%m-%d")
    cutoff = (obs - timedelta(days=31)).strftime("%Y-%m-%d")
    series_pts = [{"d": d[5:].replace("-", "/"), "date": d, "v": v} for d, v in rows if d >= cutoff]
    chg = (val - prev) if prev is not None else None
    pct = (chg / prev * 100) if (chg is not None and prev and dunit != "pt") else None
    first = series_pts[0]["v"] if series_pts else None
    return {**base, "status": "ok", "value": val, "obs_date": date,
            "prev_value": prev, "prev_obs_date": prev_date,
            "change": round(chg, 4) if chg is not None else None,
            "change_pct": round(pct, 3) if pct is not None else None,
            "month_change": round(val - first, 4) if first is not None else None,
            "month_change_pct": round((val - first) / first * 100, 3) if (first and dunit != "pt") else None,
            "fetched_at": iso(fetched), "series_pts": series_pts}

def fetch_fred(prev_group: dict | None, t: datetime) -> dict:
    prev_items = {q["id"]: q for q in (prev_group or {}).get("items", [])}
    items, ok, fail = [], [], []
    for it in FRED_ITEMS:
        q = fetch_fred_item(it, t)
        if q["status"] == "ok":
            ok.append(it[0])
        else:
            fail.append(it[0])
            old = prev_items.get(it[0])
            if old and old.get("status") in ("ok", "stale"):
                q = {**old, "status": "stale", "last_error": q.get("error"), "last_attempt_at": iso(t)}
        items.append(q)
    return {"fetched_at": iso(t), "ok": ok, "failed": fail, "items": items}

# ---------------------------------------------------------------- CoinGecko（BTC）

def fetch_btc(prev: dict | None, t: datetime) -> dict:
    base = {"id": "btc", "name": "ビットコイン（BTC/USD）", "digits": 0, "unit": "ドル",
            "source_name": "Data provided by CoinGecko", "source_url": "https://www.coingecko.com/en/coins/bitcoin"}
    try:
        p = get_json("https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"
                     "&include_24hr_change=true&include_last_updated_at=true", {"User-Agent": CHROME_UA})["bitcoin"]
        price = fnum(p.get("usd"))
        if price is None:
            raise ValueError("usd missing")
        time.sleep(1.0)
        chart_series, chart_err = [], None
        try:
            mc = get_json("https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=30", {"User-Agent": CHROME_UA})
            by_day = {}
            for ms, v in mc.get("prices", []):
                if v is None:
                    continue
                d = datetime.fromtimestamp(ms / 1000, JST)
                by_day[d.strftime("%m/%d")] = round(float(v), 2)  # 各日の最後の値
            chart_series = [{"d": k, "v": v} for k, v in by_day.items()]
        except Exception as e:
            chart_err = f"{type(e).__name__} {getattr(e, 'code', '')}"
        lu = p.get("last_updated_at")
        ch = fnum(p.get("usd_24h_change"))
        first = chart_series[0]["v"] if chart_series else None
        return {**base, "status": "ok", "price": price,
                "change_24h_pct": round(ch, 3) if ch is not None else None,
                "month_change_pct": round((price - first) / first * 100, 3) if first else None,
                "data_time": iso(datetime.fromtimestamp(lu, JST)) if lu else None,
                "fetched_at": iso(t), "series": chart_series, "chart_error": chart_err}
    except Exception as e:
        err = f"{type(e).__name__} {getattr(e, 'code', '')} {e}"[:300]
        if prev and prev.get("status") in ("ok", "stale"):
            return {**prev, "status": "stale", "last_error": err, "last_attempt_at": iso(t)}
        return {**base, "status": "unconfirmed", "error": err, "attempted_at": iso(t)}

# ---------------------------------------------------------------- Fear & Greed

FG_JA = {
    "Extreme Fear": "極度の恐怖", "Fear": "恐怖", "Neutral": "中立",
    "Greed": "強欲", "Extreme Greed": "極度の強欲",
}

def fetch_crypto_fg(t: datetime) -> dict:
    base = {"id": "crypto_fg", "name": "暗号資産 恐怖・強欲指数",
            "source_name": "alternative.me Crypto Fear & Greed Index",
            "source_url": "https://alternative.me/crypto/fear-and-greed-index/"}
    try:
        d = get_json("https://api.alternative.me/fng/?limit=31", {"User-Agent": CHROME_UA})
        rows = d.get("data") or []
        if not rows:
            raise ValueError("empty data")
        cur = rows[0]
        val = fnum(cur.get("value"))
        prev = fnum(rows[1].get("value")) if len(rows) > 1 else None
        wk = fnum(rows[7].get("value")) if len(rows) > 7 else None
        series = [{"d": datetime.fromtimestamp(int(r["timestamp"]), JST).strftime("%m/%d"), "v": fnum(r["value"])}
                  for r in reversed(rows) if fnum(r.get("value")) is not None]
        return {**base, "status": "ok", "value": val, "rating": cur.get("value_classification"),
                "rating_ja": FG_JA.get(cur.get("value_classification"), cur.get("value_classification")),
                "previous_close": prev, "previous_1_week": wk,
                "data_time": iso(datetime.fromtimestamp(int(cur["timestamp"]), JST)),
                "fetched_at": iso(t), "series": series}
    except Exception as e:
        return {**base, "status": "unconfirmed", "error": f"{type(e).__name__} {e}"[:300], "attempted_at": iso(t)}

def keep_stale(new: dict, old: dict | None, t: datetime) -> dict:
    if new.get("status") == "ok" or not old or old.get("status") not in ("ok", "stale"):
        return new
    return {**old, "status": "stale", "last_error": new.get("error"), "last_attempt_at": iso(t)}

def fetch_sentiment(prev: dict | None, t: datetime) -> dict:
    p = prev or {}
    cfg = keep_stale(fetch_crypto_fg(t), p.get("crypto"), t)
    return {"fetched_at": iso(t), "crypto": cfg}

# ---------------------------------------------------------------- Prediction markets

MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
          "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}
MONTH_EN = {v: k.lower() for k, v in MONTHS.items()}
K_OUT = [("C26", "cut_big", "0.50%以上の利下げ"), ("C25", "cut25", "0.25%の利下げ"),
         ("H0", "hold", "据え置き"), ("H25", "hike25", "0.25%の利上げ"), ("H26", "hike_big", "0.50%以上の利上げ")]
P_OUT = {"50+ bps decrease": "cut_big", "25 bps decrease": "cut25", "No change": "hold",
         "25 bps increase": "hike25", "50+ bps increase": "hike_big"}
OUT_LABEL = {k: lab for _, k, lab in K_OUT}
OUT_ORDER = [k for _, k, _ in K_OUT]

def fetch_kalshi(t: datetime) -> dict:
    url = "https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker=KXFEDDECISION&status=open&limit=200"
    base = {"source_name": "Kalshi", "api_url": url}
    try:
        d = get_json(url, {"User-Agent": CHROME_UA})
        events: dict[str, dict] = {}
        for m in d.get("markets", []):
            ev = m.get("event_ticker", "")
            suffix = ev.split("-")[-1]  # e.g. 27JAN
            try:
                yy, mon = int(suffix[:2]), MONTHS[suffix[2:]]
            except Exception:
                continue
            year = 2000 + yy
            close = parse_iso(m.get("close_time"))
            if close and close < t:
                continue
            e = events.setdefault(ev, {"event": ev, "year": year, "month": mon,
                                       "label": f"{year}年{mon}月FOMC", "close_time": iso(close), "outcomes": {}})
            code = m.get("ticker", "").split("-")[-1]
            key = next((k for c, k, _ in K_OUT if c == code), None)
            if not key:
                continue
            bid, ask = fnum(m.get("yes_bid_dollars")), fnum(m.get("yes_ask_dollars"))
            prevp = fnum(m.get("previous_price_dollars"))
            if bid is None and ask is None:
                prob = None
            elif bid is None or ask is None or (bid == 0 and ask == 0):
                prob = fnum(m.get("last_price_dollars"))
            else:
                prob = (bid + ask) / 2
            e["outcomes"][key] = {
                "key": key, "label": OUT_LABEL[key], "ticker": m.get("ticker"),
                "prob": round(prob * 100, 1) if prob is not None else None,
                "bid": round(bid * 100, 1) if bid is not None else None,
                "ask": round(ask * 100, 1) if ask is not None else None,
                "prev": round(prevp * 100, 1) if prevp is not None else None,
            }
        evs = sorted(events.values(), key=lambda e: (e["year"], e["month"]))
        for e in evs:
            e["url"] = f"https://kalshi.com/markets/kxfeddecision/fed-meeting/{e['event'].lower()}"
        return {**base, "status": "ok" if evs else "unconfirmed", "fetched_at": iso(t), "events": evs}
    except Exception as e:
        return {**base, "status": "unconfirmed", "error": f"{type(e).__name__} {e}"[:300], "attempted_at": iso(t), "events": []}

def fetch_polymarket(t: datetime) -> dict:
    url = "https://gamma-api.polymarket.com/events?closed=false&tag_slug=fed&limit=100"
    base = {"source_name": "Polymarket", "api_url": url}
    try:
        d = get_json(url, {"User-Agent": CHROME_UA})
        events = []
        for e in d:
            title = (e.get("title") or "").strip()
            # 「Fed Decision in January?」形式のみ対象
            if not title.lower().startswith("fed decision in "):
                continue
            end = parse_iso(e.get("endDate"))
            mon_name = title[len("Fed Decision in "):].rstrip("?").strip().split()[0].lower()[:3]
            mon = MONTHS.get(mon_name.upper())
            if not mon or not end:
                continue
            year = end.astimezone(JST).year
            outs = {}
            for mk in e.get("markets", []):
                if mk.get("closed"):
                    continue
                key = P_OUT.get((mk.get("groupItemTitle") or "").strip())
                if not key:
                    continue
                bid, ask = fnum(mk.get("bestBid")), fnum(mk.get("bestAsk"))
                try:
                    op = fnum(json.loads(mk.get("outcomePrices") or "[]")[0])
                except Exception:
                    op = None
                if bid is not None and ask is not None and ask > 0:
                    prob, method = (bid + ask) / 2, "mid"
                else:
                    prob, method = op, "outcomePrices"
                d1 = fnum(mk.get("oneDayPriceChange"))
                outs[key] = {"key": key, "label": OUT_LABEL[key],
                             "prob": round(prob * 100, 1) if prob is not None else None,
                             "bid": round(bid * 100, 1) if bid is not None else None,
                             "ask": round(ask * 100, 1) if ask is not None else None,
                             "change_1d": round(d1 * 100, 1) if d1 is not None else None,
                             "method": method}
            if outs:
                events.append({"event": e.get("slug"), "year": year, "month": mon,
                               "label": f"{year}年{mon}月FOMC", "end_date": iso(end),
                               "url": f"https://polymarket.com/event/{e.get('slug')}", "outcomes": outs})
        events.sort(key=lambda e: (e["year"], e["month"]))
        return {**base, "status": "ok" if events else "unconfirmed", "fetched_at": iso(t), "events": events}
    except Exception as e:
        return {**base, "status": "unconfirmed", "error": f"{type(e).__name__} {e}"[:300], "attempted_at": iso(t), "events": []}

def fetch_predictions(prev: dict | None, t: datetime) -> dict:
    p = prev or {}
    k = fetch_kalshi(t)
    pm = fetch_polymarket(t)
    if k["status"] != "ok" and (p.get("kalshi") or {}).get("status") in ("ok", "stale"):
        k = {**p["kalshi"], "status": "stale", "last_error": k.get("error"), "last_attempt_at": iso(t)}
    if pm["status"] != "ok" and (p.get("polymarket") or {}).get("status") in ("ok", "stale"):
        pm = {**p["polymarket"], "status": "stale", "last_error": pm.get("error"), "last_attempt_at": iso(t)}
    return {"fetched_at": iso(t), "kalshi": k, "polymarket": pm,
            "note": "確率であって結果ではありません"}

# ---------------------------------------------------------------- Sybil views

NIKKEI_WORDS = ("日経平均", "日経VI", "日経平均VI", "nk225")

def load_sybil(t: datetime) -> dict:
    base = {"title": "シビルの注目ライン（推測）", "items": [], "status": "unconfirmed"}
    files = sorted(glob.glob(os.path.join(SOZAI_DIR, "*.json")))
    src_dir = SOZAI_DIR
    if not files:
        files = sorted(glob.glob(os.path.join(SOZAI_SNAPSHOT, "*.json")))
        src_dir = SOZAI_SNAPSHOT
    log = os.path.join(src_dir, "views_log.jsonl")
    entries = []
    if os.path.exists(log):
        try:
            with open(log, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            entries.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
        except OSError:
            pass
    latest_file = files[-1] if files else None
    rows = []
    if entries:
        rows = entries[-6:]
        origin = os.path.basename(log)
    elif latest_file:
        try:
            with open(latest_file, encoding="utf-8") as f:
                rows = json.load(f)
            origin = os.path.basename(latest_file)
        except Exception as e:
            return {**base, "error": str(e)}
    else:
        return {**base, "error": "sozai not found"}
    items = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        text = " ".join(str(r.get(k, "")) for k in ("headline", "source_url"))
        is_vi = "日経VI" in text or "nk225vi" in text
        is_n225 = (not is_vi) and ("日経平均" in text or "nk225" in text) and "先物" not in text
        headline = r.get("headline")
        view = r.get("view")
        value = r.get("value")
        if is_n225:
            # 日経平均の数値は載せない。水準を含む見立てはシビル了承の言い換えに置き換える
            headline = "日経平均（数値は掲載準備中）"
            value = None
            if view and re.search(r"\d", view):
                view = "推測：節目を割り込んで終わると、下値を試す展開になりやすい（シビルの見方・推測）"
        elif is_vi:
            headline = "日経VI（数値は掲載準備中）"
            value = None
            if view and re.search(r"\d", view):
                # 「30を超える」のような日経VIの水準を「節目」に置き換える
                view = re.sub(r"\d+(?:\.\d+)?", "節目", view)
        is_cnn = "CNN" in text.upper() or "cnn.com" in text
        if is_cnn:
            # CNN恐怖・強欲指数の数値は載せない（リンクのみ）
            zone = next((z for z in ("極度の恐怖", "極度の強欲", "恐怖", "強欲", "中立") if z in str(headline or "") + str(value or "")), None)
            headline = f"CNN恐怖・強欲指数は{zone}圏（数値はCNNのページで）" if zone else "CNN恐怖・強欲指数（数値はCNNのページで）"
            value = None
            if view and re.search(r"\d", view):
                # 「25を回復するまでは」のような指数の水準を「節目」に置き換える
                view = re.sub(r"\d+(?:\.\d+)?", "節目", view)
        items.append({
            "headline": headline,
            "value": value,
            "view": view,
            "data_time": r.get("data_time"),
            "grade": r.get("grade"),
            "source_url": r.get("source_url"),
        })
    return {**base, "status": "ok" if items else "unconfirmed", "origin": origin, "items": items,
            "loaded_at": iso(t)}

# ---------------------------------------------------------------- schedule logic

def last_slot(t: datetime, hours: tuple[int, ...]) -> datetime:
    """t 以前で最も新しい、JST の指定時刻（時）"""
    cands = []
    for day_off in (0, -1):
        d = t + timedelta(days=day_off)
        for h in hours:
            c = d.replace(hour=h, minute=0, second=0, microsecond=0)
            if c <= t:
                cands.append(c)
    return max(cands)

def minutes_since(s: str | None, t: datetime) -> float:
    d = parse_iso(s)
    return 1e9 if d is None else (t - d).total_seconds() / 60

def plan(prev: dict, t: datetime, force: bool) -> dict:
    g = prev.get("groups", {}) if prev else {}
    fred_at = parse_iso((g.get("fred") or {}).get("fetched_at"))
    btc_age = minutes_since((g.get("btc") or {}).get("fetched_at"), t)
    p_age = minutes_since((g.get("predictions") or {}).get("fetched_at"), t)
    s_at = parse_iso((g.get("sentiment") or {}).get("fetched_at"))
    fred_slot = last_slot(t, (7, 12, 18))
    fg_slot = last_slot(t, (7, 18))
    return {
        "fred": force or fred_at is None or fred_at < fred_slot,
        "btc": force or btc_age >= 28,
        "predictions": force or p_age >= 28,
        "sentiment": force or s_at is None or s_at < fg_slot,
        "_info": {"fred_slot": iso(fred_slot), "fg_slot": iso(fg_slot),
                  "btc_age_min": round(btc_age, 1) if btc_age < 1e8 else None,
                  "predictions_age_min": round(p_age, 1) if p_age < 1e8 else None},
    }

# ---------------------------------------------------------------- main

LINKS = {"x": "https://x.com/youN71285073", "note": "https://note.com/honest_worm7060"}

# 数値を載せずリンクだけにする項目（「数値の掲載は準備中」）
LINK_ONLY = [
    {"id": "nk225f", "name": "日経平均先物", "source": "JPX（大阪取引所）", "url": "https://www.jpx.co.jp/derivatives/products/domestic/225futures/index.html"},
    {"id": "vix", "name": "VIX（米恐怖指数）", "source": "Cboe", "url": "https://www.cboe.com/tradable_products/vix/"},
    {"id": "spx", "name": "S&P500", "source": "S&P Dow Jones Indices", "url": "https://www.spglobal.com/spdji/en/indices/equity/sp-500/"},
    {"id": "ndx", "name": "NASDAQ総合", "source": "Nasdaq", "url": "https://www.nasdaq.com/market-activity/index/comp"},
    {"id": "gold", "name": "金価格（LBMA金価格）", "source": "LBMA", "url": "https://www.lbma.org.uk/prices-and-data/precious-metal-prices"},
    {"id": "cnn_fg", "name": "CNN 恐怖・強欲指数（米国株）", "source": "CNN", "url": "https://edition.cnn.com/markets/fear-and-greed"},
]

NIKKEI_LINKS = [
    {"id": "nk225", "name": "日経平均株価", "source": "日経", "url": "https://indexes.nikkei.co.jp/nkave/index/profile?idx=nk225"},
    {"id": "nk225vi", "name": "日経平均ボラティリティー・インデックス（日経VI）", "source": "日経", "url": "https://indexes.nikkei.co.jp/nkave/index/profile?idx=nk225vi"},
]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-plan", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    t = now_jst()
    prev = {}
    if os.path.exists(a.out):
        try:
            with open(a.out, encoding="utf-8") as f:
                prev = json.load(f)
        except Exception:
            prev = {}
    p = plan(prev, t, a.force)
    print(f"[{iso(t)}] plan:", json.dumps(p, ensure_ascii=False))
    if a.dry_plan:
        return 0

    # 旧グループ（Yahoo の quotes など）は引き継がない
    groups = {k: v for k, v in prev.get("groups", {}).items() if k in ("fred", "btc", "predictions", "sentiment")}
    if "sentiment" in groups:
        groups["sentiment"].pop("cnn", None)
    if p["fred"] or "fred" not in groups:
        groups["fred"] = fetch_fred(groups.get("fred"), t)
    if p["btc"] or "btc" not in groups:
        groups["btc"] = fetch_btc(groups.get("btc"), t)
    if p["predictions"] or "predictions" not in groups:
        groups["predictions"] = fetch_predictions(groups.get("predictions"), t)
    if p["sentiment"] or "sentiment" not in groups:
        groups["sentiment"] = fetch_sentiment(groups.get("sentiment"), t)

    out = {
        "schema": 1,
        "generated_at": iso(t),
        "timezone": "Asia/Tokyo",
        "links": LINKS,
        "nikkei_links": NIKKEI_LINKS,
        "link_only": LINK_ONLY,
        "schema_note": "v2: Yahoo・CNN の数値は使わない",
        "groups": groups,
        "sybil": load_sybil(t),
        "calendar": {
            "status": "placeholder",
            "note": "今週の予定は未入力です（確認済みの日程が入りしだい掲載します）。",
            "items": [],
        },
        "disclaimer": "投資判断はご自身で",
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    tmp = a.out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, a.out)

    # summary
    fr = groups["fred"]
    print("fred ok:", fr["ok"], "failed:", fr["failed"])
    for it in fr["items"]:
        print("  ", it["id"], it["status"], it.get("value"), "obs", it.get("obs_date"), "prev", it.get("prev_value"), it.get("prev_obs_date"),
              "chg", it.get("change"), "fetched", it.get("fetched_at"), "pts", len(it.get("series_pts", [])), it.get("error", ""))
    b = groups["btc"]
    print("  btc", b["status"], b.get("price"), "24h%", b.get("change_24h_pct"), "data", b.get("data_time"), "fetched", b.get("fetched_at"),
          "pts", len(b.get("series", [])), b.get("chart_error") or "", b.get("error", ""))
    x = groups["sentiment"]["crypto"]
    print("  crypto_fg", x["status"], x.get("value"), x.get("rating"), x.get("data_time"), x.get("error", ""))
    pr = groups["predictions"]
    for k in ("kalshi", "polymarket"):
        x = pr[k]
        print("  ", k, x["status"], [(e["label"], {kk: v["prob"] for kk, v in e["outcomes"].items()}) for e in x["events"][:2]], x.get("error", ""))
    print("sybil:", out["sybil"]["status"], out["sybil"].get("origin"), [i["view"] for i in out["sybil"]["items"]])
    return 0

if __name__ == "__main__":
    sys.exit(main())
