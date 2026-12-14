# -*- coding: utf-8 -*-
"""
종목 대시보드 - 매일 배치 (GitHub Actions)

1) 공통 경제지표 → public/common/macro.json   (즉시 계산 API 도 이 파일을 사용)
2) 즐겨찾기 종목 → public/data/{티커}.json + public/stocks.json (Chronos-2 포함, 예측 로그 저장)

사용:
  python scripts/fetch_data.py                 # 전체
  python scripts/fetch_data.py --only IREN     # 즐겨찾기 일부만
  python scripts/fetch_data.py --demo          # 네트워크 없이 합성 데이터
검색한 임의 티커는 api/analyze.py 가 요청 시 계산합니다.
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "api"))

from _lib.analysis import analyze_stock, r  # noqa: E402
from _lib.forecast import demo_ohlc  # noqa: E402
from _lib.short_data import short_volume  # noqa: E402
from _lib.sources import MACRO_NOTES, collect_macro, fallback_symbols  # noqa: E402

CONFIG = ROOT / "config.json"
OUT_DIR = ROOT / "public" / "data"
INDEX = ROOT / "public" / "stocks.json"
COMMON = ROOT / "public" / "common" / "macro.json"
KST = timezone(timedelta(hours=9))
FEATURE_KEYS = {"VIX", "VIXTS", "SOX", "US10Y", "DXY", "HYOAS", "S5FI"}  # 예측 모델 입력 (긴 이력 필요)


def load_config():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    favs = cfg.get("favorites") or cfg.get("stocks") or []
    for st in favs:
        st["underlying"] = st["underlying"].strip().upper()
        st.setdefault("label", st["underlying"])
        st.setdefault("news_keywords", [])
        st.setdefault("peers", [])
    cfg["favorites"] = favs
    cfg.setdefault("macro", [])
    cfg.setdefault("forecast", {"enabled": True, "chronos": True})
    cfg.setdefault("options", {"enabled": True, "expiries": 6, "strike_band": 0.3})
    return cfg


def download_closes(tickers):
    import yfinance as yf
    data = yf.download(list(tickers), period="5y", auto_adjust=True, progress=False, threads=True)
    close = data["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(name=tickers[0])
    close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
    return close


def download_ohlc(ticker):
    import yfinance as yf
    d = yf.download([ticker], period="5y", auto_adjust=True, progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d = d.xs(ticker, axis=1, level=-1)
    d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
    return d[["Open", "High", "Low", "Close"]].dropna()


def fetch_info(ticker):
    try:
        import yfinance as yf
        return yf.Ticker(ticker).info or {}
    except Exception as e:  # noqa: BLE001
        print(f"[경고] {ticker} 정보 조회 실패: {e}")
        return {}


def demo_closes(favs, macro_items):
    idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=1300)
    out = {}
    for k, st in enumerate(favs):
        rng = np.random.default_rng(7 + k)
        u = (120 / (k + 1)) * np.cumprod(1 + rng.normal(0.0012, 0.03 + 0.01 * k, len(idx)))
        days = int(st.get("demo_days", 1300))
        out[st["underlying"]] = np.where(np.arange(len(idx)) < len(idx) - days, np.nan, u)
    rng = np.random.default_rng(99)
    for it in macro_items:
        if it["source"] != "yahoo" or it["symbol"] in out:
            continue
        base = {"^VIX": 16, "^VIX3M": 19, "^TNX": 4.2, "^TYX": 4.6, "^MOVE": 85, "JPY=X": 152,
                "CL=F": 70, "GC=F": 2600, "BTC-USD": 95000, "ETH-USD": 3500, "^GSPC": 6000,
                "^NDX": 21000, "^SOX": 5200, "069500.KS": 38000, "DX-Y.NYB": 104}.get(it["symbol"], 100)
        out[it["symbol"]] = base * np.exp(np.cumsum(rng.normal(0, 0.008, len(idx))))
    return pd.DataFrame(out, index=idx)


def write_common(macro_series, items):
    ser = {}
    for it in items:
        s = macro_series.get(it["key"])
        if s is None or s.dropna().empty:
            continue
        s = s.dropna().tail(1300 if it["key"] in FEATURE_KEYS else 400)
        ser[it["key"]] = {"d": [d.strftime("%Y-%m-%d") for d in s.index], "v": [r(v, 5) for v in s]}
    COMMON.parent.mkdir(parents=True, exist_ok=True)
    COMMON.write_text(json.dumps({
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "items": items, "notes": dict(MACRO_NOTES), "series": ser,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"저장: public/common/macro.json ({len(ser)}개 지표, {COMMON.stat().st_size // 1024}KB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    favs = cfg["favorites"]
    if args.only:
        want = {x.upper() for x in args.only}
        favs = [s for s in favs if s["underlying"] in want]

    base_items = cfg["macro"]
    all_items, seen = [], set()
    for it in base_items + [p for s in cfg["favorites"] for p in s["peers"]]:
        if it["key"] not in seen:
            all_items.append(it)
            seen.add(it["key"])

    tickers = [s["underlying"] for s in cfg["favorites"]]
    tickers += [it["symbol"] for it in all_items if it["source"] == "yahoo"] + fallback_symbols(all_items)
    tickers = list(dict.fromkeys(tickers))

    closes = demo_closes(cfg["favorites"], all_items) if args.demo else download_closes(tickers)
    macro_all = collect_macro(all_items, closes, demo=args.demo)
    write_common(macro_all, base_items)

    syms = [s["underlying"] for s in favs]
    sv_all = None
    if not args.demo:
        try:
            sv_all = short_volume(syms)
        except Exception as e:  # noqa: BLE001
            print(f"[경고] FINRA 일별 공매도 수집 실패: {e}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {"stocks": []}
    prev = {x["ticker"]: x for x in index.get("stocks", [])}
    for st in favs:
        U = st["underlying"]
        print(f"===== {U} =====")
        try:
            ohlc = demo_ohlc(closes[U]) if args.demo else download_ohlc(U)
        except Exception as e:  # noqa: BLE001
            print(f"[경고] {U} 시세 조회 실패: {e}")
            continue
        if ohlc.empty:
            print(f"[경고] {U} 시세 없음 - 건너뜀")
            continue
        info = {"shortName": st["label"]} if args.demo else fetch_info(U)
        data = analyze_stock(U, ohlc, info, macro_all, base_items + st["peers"], cfg,
                             label=st["label"], news_keywords=st["news_keywords"], sv=sv_all, demo=args.demo,
                             use_chronos=True, log_path=ROOT / "data" / f"forecast_log_{U}.csv",
                             macro_notes=MACRO_NOTES)
        (OUT_DIR / f"{U}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        h = data["outlook"]["history"]["close"]
        prev[U] = {"ticker": U, "label": st["label"], "name": data["underlying"]["name"],
                   "close": h[-1], "chg_pct": r((h[-1] / h[-2] - 1) * 100, 2) if len(h) > 1 and h[-2] else None,
                   "events": len(data["events"]), "date": data["outlook"]["history"]["dates"][-1],
                   "warn": sum(1 for x in data["status"] if x["level"] != "ok")}
        print(f"저장: public/data/{U}.json (이벤트 {len(data['events'])}건)")

    order = [s["underlying"] for s in cfg["favorites"]]
    INDEX.write_text(json.dumps({"generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
                                 "demo": bool(args.demo), "stocks": [prev[t] for t in order if t in prev]},
                                ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: public/stocks.json ({len(order)}종목)")


if __name__ == "__main__":
    main()
