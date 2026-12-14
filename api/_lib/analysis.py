# -*- coding: utf-8 -*-
"""
종목 분석 공통 모듈
- 배치(scripts/fetch_data.py): 즐겨찾기 종목을 매일 미리 계산 (Chronos-2 포함, 예측 로그 저장)
- 즉시 계산(api/analyze.py): 검색한 티커를 요청 시 계산 (Chronos-2 제외, 로그 저장 안 함)
"""

import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from .forecast import run_forecast
from .news import collect_news
from .options_data import build as build_options, demo_chains, fetch_options
from .short_data import collect_short
from .summary import build_events, build_status

KST = timezone(timedelta(hours=9))


def r(x, n=4):
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, n)


def pct(x, n=3):
    return r(None if x is None else x * 100, n)


def rsi(series, n=14):
    d = series.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def outlook(u, info):
    u = u.dropna()
    last = u.iloc[-1]
    ma = {k: u.rolling(k).mean() for k in (20, 50, 200)}
    rsi14 = rsi(u).iloc[-1]
    vol20 = u.pct_change().tail(20).std() * math.sqrt(252)
    hi52, lo52 = u.tail(252).max(), u.tail(252).min()
    pos52 = (last - lo52) / (hi52 - lo52) if hi52 > lo52 else None
    m20, m50, m200 = (ma[k].iloc[-1] for k in (20, 50, 200))
    tgt = info.get("targetMeanPrice")
    analyst = {
        "target_mean": r(tgt, 2), "target_high": r(info.get("targetHighPrice"), 2),
        "target_low": r(info.get("targetLowPrice"), 2),
        "n": info.get("numberOfAnalystOpinions"),
        "recommendation": info.get("recommendationKey"),
        "upside_pct": pct(tgt / last - 1, 1) if tgt else None,
    }
    earn = None
    for k in ("earningsTimestampStart", "earningsTimestamp"):
        ts = info.get(k)
        if ts:
            try:
                d = datetime.fromtimestamp(int(ts), tz=KST).date()
                if d >= datetime.now(KST).date() - timedelta(days=1):
                    earn = d.isoformat()
                    break
            except (TypeError, ValueError, OSError):
                pass
    hist = u.tail(130)
    return {
        "earnings_date": earn,
        "listed_days": int(len(u)),
        "price": r(last, 2), "ma20": r(m20, 2), "ma50": r(m50, 2), "ma200": r(m200, 2),
        "rsi14": r(rsi14, 1), "vol20_ann_pct": pct(vol20, 1),
        "high52": r(hi52, 2), "low52": r(lo52, 2), "pos52_pct": pct(pos52, 0) if pos52 is not None else None,
        "ret_1m_pct": pct(u.iloc[-1] / u.iloc[-22] - 1, 1) if len(u) > 22 else None,
        "ret_3m_pct": pct(u.iloc[-1] / u.iloc[-64] - 1, 1) if len(u) > 64 else None,
        "analyst": analyst,
        "history": {
            "dates": [d.strftime("%Y-%m-%d") for d in hist.index],
            "close": [r(v, 2) for v in hist],
            "ma20": [r(v, 2) for v in ma[20].reindex(hist.index)],
            "ma50": [r(v, 2) for v in ma[50].reindex(hist.index)],
        },
    }


def macro_block(series, u, items):
    out = []
    ur = u.pct_change()
    for it in items:
        s = series.get(it["key"])
        if s is None or len(s.dropna()) < 10:
            continue
        s = s.dropna()
        level = it.get("kind") == "level"
        chg = s.diff() if level else s.pct_change()
        tail = s.tail(90)
        both = pd.concat([ur, chg], axis=1, join="inner").dropna().tail(60)
        out.append({
            "key": it["key"], "name": it["name"], "group": it.get("group", "기타"),
            "source": it["source"], "symbol": it.get("symbol", ""), "kind": it.get("kind", "price"),
            "dates": [d.strftime("%Y-%m-%d") for d in tail.index],
            "values": [r(v, 4) for v in tail],
            "last": r(s.iloc[-1], 4), "last_date": s.index[-1].strftime("%Y-%m-%d"),
            "chg_1d": r(s.iloc[-1] - s.iloc[-2], 4) if len(s) > 1 else None,
            "chg_1d_pct": pct(s.iloc[-1] / s.iloc[-2] - 1, 2) if len(s) > 1 and s.iloc[-2] else None,
            "corr60": r(both.iloc[:, 0].corr(both.iloc[:, 1]), 2) if len(both) > 20 else None,
        })
    return out


def options_block(opt_cfg, ticker, spot, demo):
    if not opt_cfg.get("enabled", True):
        return None
    band = float(opt_cfg.get("strike_band", 0.3))
    n = int(opt_cfg.get("expiries", 6))
    try:
        if demo:
            return build_options(ticker, spot, demo_chains(spot, n), band)
        return fetch_options(ticker, spot, n, band)
    except Exception as e:  # noqa: BLE001
        print(f"[경고] {ticker} 옵션 조회 실패: {e}")
        return None


def analyze_stock(ticker, ohlc, info, macro_series, macro_items, cfg, *, label=None, news_keywords=None,
                  sv=None, demo=False, use_chronos=False, log_path=None, macro_notes=None, on_demand=False):
    """한 종목 분석 결과(dict). ohlc: Open/High/Low/Close DataFrame, info: Yahoo 기본정보 dict"""
    ohlc = ohlc.dropna()
    u = ohlc["Close"]
    name = info.get("shortName") or info.get("longName") or label or ticker
    if not news_keywords:
        news_keywords = [{"q": name if name != ticker else f"{ticker} stock", "lang": "en"},
                         {"q": f"{name} 주가" if name != ticker else f"{ticker} 주가", "lang": "ko"}]
    fc_cfg = cfg.get("forecast", {})
    forecast = None
    if fc_cfg.get("enabled", True):
        try:
            forecast = run_forecast(ohlc, macro_series, [], {}, demo=demo, log_path=log_path,
                                    use_chronos=use_chronos and fc_cfg.get("chronos", True))
            if forecast is not None and on_demand and not use_chronos:
                forecast["notes"].append("즉시 계산 종목은 Chronos-2를 생략합니다 (즐겨찾기에 추가하면 매일 포함)")
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            print(f"[경고] {ticker} 예측 실패: {e}")

    data = {
        "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "demo": bool(demo),
        "on_demand": bool(on_demand),
        "underlying": {"ticker": ticker, "name": name, "currency": info.get("currency") or ""},
        "etfs": [], "daily": [],
        "outlook": outlook(u, info),
        "macro": macro_block(macro_series, u, macro_items),
        "forecast": forecast,
        "options": options_block(cfg.get("options", {}), ticker, float(u.iloc[-1]), demo),
        "news": collect_news(news_keywords, demo=demo),
        "short": collect_short([ticker], {ticker: info}, demo=demo, sv=sv,
                               days=30 if on_demand else 60),
        "mode": "single",
        "macro_notes": {k: v for k, v in (macro_notes or {}).items() if k in {it["key"] for it in macro_items}},
    }
    data["status"] = build_status(data, {"leveraged": [], "macro": macro_items})
    if forecast and on_demand and not use_chronos:  # 즉시 계산의 Chronos 생략은 정상 → 경고로 세지 않음
        for st in data["status"]:
            if st["name"] == "예측 모델" and all(("이력" in n or "즉시 계산" in n) for n in forecast["notes"]):
                st["level"] = "ok"
    data["events"] = build_events(data)
    return data
