# -*- coding: utf-8 -*-
"""
Vercel Python 서버리스 함수: /api/analyze?ticker=XXXX
검색한 티커를 요청 시 분석해 JSON 으로 돌려준다 (즐겨찾기와 같은 형식).
- 공통 경제지표는 매일 배치가 만든 /common/macro.json 을 사용
- Chronos-2 는 함수 용량 한도 때문에 제외 (ATR·피벗·GJR-GARCH·LightGBM)
- 결과는 CDN 에 1시간 캐시 (같은 티커 재조회는 즉시 응답)
"""

import json
import math
import os
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = HERE.parent
TICKER_RE = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
DEFAULT_CFG = {"forecast": {"enabled": True, "chronos": False},
               "options": {"enabled": True, "expiries": 6, "strike_band": 0.3}}


def clean(o):
    """NaN/Inf → null (JSON 표준)"""
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


def load_common(host):
    import pandas as pd
    raw = None
    local = ROOT / "public" / "common" / "macro.json"
    if local.exists():
        raw = json.loads(local.read_text(encoding="utf-8"))
    elif host:
        import requests
        r = requests.get(f"https://{host}/common/macro.json", timeout=20)
        r.raise_for_status()
        raw = r.json()
    if not raw:
        return {}, [], {}, None
    series = {k: pd.Series(v["v"], index=pd.to_datetime(v["d"]), dtype=float) for k, v in raw["series"].items()}
    return series, raw.get("items", []), raw.get("notes", {}), raw.get("generated_at")


def load_cfg():
    p = ROOT / "config.json"
    if p.exists():
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
            return {"forecast": {**c.get("forecast", {}), "chronos": False},
                    "options": c.get("options", DEFAULT_CFG["options"])}
        except (ValueError, OSError):
            pass
    return DEFAULT_CFG


def run(ticker, host, demo=False):
    import numpy as np
    import pandas as pd
    from _lib.analysis import analyze_stock
    from _lib.forecast import demo_ohlc

    series, items, notes, common_at = load_common(host)
    if demo:
        idx = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=900)
        rng = np.random.default_rng(abs(hash(ticker)) % 2**32)
        close = pd.Series(30 * np.cumprod(1 + rng.normal(0.001, 0.035, len(idx))), idx)
        ohlc, info = demo_ohlc(close), {"shortName": f"{ticker} (데모)"}
    else:
        import yfinance as yf
        try:
            yf.set_tz_cache_location("/tmp/yf-cache")  # 서버리스는 /tmp 만 쓰기 가능
        except Exception:  # noqa: BLE001
            pass
        d = yf.download([ticker], period="5y", auto_adjust=True, progress=False, threads=False)
        if d is None or d.empty:
            raise LookupError(f"'{ticker}' 시세를 찾을 수 없습니다. 티커를 확인하세요 (예: 국내 005930.KS)")
        if isinstance(d.columns, pd.MultiIndex):
            d = d.xs(ticker, axis=1, level=-1)
        d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
        ohlc = d[["Open", "High", "Low", "Close"]].dropna()
        if len(ohlc) < 30:
            raise LookupError(f"'{ticker}' 거래 이력이 너무 짧습니다 ({len(ohlc)}일)")
        try:
            info = yf.Ticker(ticker).info or {}
        except Exception:  # noqa: BLE001
            info = {}
    data = analyze_stock(ticker, ohlc, info, series, items, load_cfg(), demo=demo,
                         on_demand=True, macro_notes=notes)
    data["common_generated_at"] = common_at
    if not series:
        data["status"].insert(0, {"name": "공통 경제지표", "level": "warn",
                                  "detail": "common/macro.json 없음 (배치 워크플로를 먼저 실행하세요)", "last": None})
    return data


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        t = (q.get("ticker", [""])[0] or "").strip().upper()
        demo = q.get("demo", ["0"])[0] == "1"
        host = self.headers.get("x-forwarded-host") or self.headers.get("host")
        if not TICKER_RE.match(t):
            return self._send(400, {"error": "티커 형식이 올바르지 않습니다 (예: IREN, ABSI, 005930.KS)"})
        try:
            data = run(t, host, demo)
            self._send(200, data, cache=True)
        except LookupError as e:
            self._send(404, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._send(500, {"error": f"분석 중 오류: {e}"})

    def _send(self, code, obj, cache=False):
        body = json.dumps(clean(obj), ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "public, s-maxage=3600, stale-while-revalidate=86400" if cache else "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
