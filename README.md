# 종목 대시보드 (즐겨찾기 탭 + 티커 검색)

상단 검색창에 **아무 미국·국내 티커**를 입력하면 그 자리에서 분석해 보여주고, 자주 보는 종목은 **즐겨찾기 탭**으로 매일 미리 계산해 둡니다.

```
[매일 08:40 KST, GitHub Actions]  scripts/fetch_data.py
   ├ 공통 경제지표·S&P500 시장폭·풋콜비율 → public/common/macro.json
   └ 즐겨찾기 종목 (Chronos-2 포함, 예측 로그 저장) → public/data/{티커}.json, public/stocks.json
[티커 검색 시, Vercel 함수]  api/analyze.py?ticker=XXX
   └ 가격·예측(ATR·피벗·GJR-GARCH·LightGBM)·옵션·공매도·뉴스 즉시 계산 + 공통 지표 결합 (1시간 캐시)
[뉴스 실시간 검색]  api/news.js
```

| | 즐겨찾기 탭 | 검색 종목 |
|---|---|---|
| 계산 시점 | 매 거래일 아침 | 조회할 때 (첫 조회 10~20초, 이후 1시간 캐시) |
| 다음 날 범위 예측 | ATR · GJR-GARCH · **Chronos-2** | ATR · GJR-GARCH |
| 방향 확률 · 성적표 | 포함 | 포함 |
| 일별 예측 기록(채점) | 저장 | 없음 |
| 동종·관련 종목 지표 | 설정한 종목 | 없음 (공통 지표만) |

## 즐겨찾기 추가·삭제 (`config.json` → `favorites`)

```json
{ "underlying": "IREN", "label": "IREN",
  "news_keywords": [{ "q": "아이렌", "lang": "ko" }, { "q": "IREN Limited", "lang": "en" }],
  "peers": [ { "key": "CIFR", "name": "Cipher Mining", "group": "동종·관련 종목", "source": "yahoo", "symbol": "CIFR", "kind": "price" } ] }
```
커밋하면 워크플로가 자동으로 다시 실행됩니다. 주소 `…/#티커`로 어떤 종목이든 바로 열 수 있습니다(즐겨찾기가 아니면 즉시 계산).

## 파일 구성

- `api/_lib/` 분석 코드 (배치와 검색 API가 함께 사용)
- `api/analyze.py` 검색 티커 즉시 계산 함수, `api/news.js` 뉴스 검색 함수
- `scripts/fetch_data.py` 매일 배치
- `requirements.txt` Vercel 함수용(가벼운 패키지만), `requirements-batch.txt` Actions용(Chronos 포함)
- `.vercelignore` 배치 전용 파일은 Vercel 배포에서 제외

## Secrets / 환경변수

| 위치 | 이름 | 용도 |
|---|---|---|
| GitHub → Settings → Secrets → Actions | `FRED_API_KEY` | 금리·하이일드 스프레드 (필수 권장) |
| GitHub (선택) | `FINRA_CLIENT_ID`, `FINRA_CLIENT_SECRET` | 공매도 잔고 이력 (없으면 Yahoo 최근 2회분) |
| Vercel → Project → Settings → Environment Variables (선택) | `FINRA_CLIENT_ID`, `FINRA_CLIENT_SECRET` | 검색 종목의 공매도 잔고 이력 |

## 화면 구성 (탭마다 동일)

오늘의 요약(자동 이벤트 + 데이터 상태) → 가격·전망 → 다음 거래일 예측 → 옵션 → 공매도 → 키워드 뉴스 → 경제지표. 탭에는 종가·등락률, 이벤트 수, 데이터 이상(⚠)이 표시됩니다. 검색 종목은 🔍 임시 탭과 '최근' 목록에 표시됩니다.

- 상장 이력이 짧은 종목(예: QNT)은 GJR-GARCH(200거래일 미만)와 방향 확률(학습 표본 부족)을 자동으로 생략하고 이유를 표시합니다. 이력이 쌓이면 자동으로 켜집니다.

## 처음 설정 (한 번만)

1. **GitHub에 올리기**: 새 저장소를 만들고 이 폴더 **안의 내용**을 저장소 최상위에 업로드합니다. `.github`, `api`, `data` 폴더도 함께 올려야 합니다. 웹 업로드에서 `.github`이 빠지면 Add file → Create new file로 `.github/workflows/update.yml`을 직접 만드세요.
2. **Actions 쓰기 권한**: 저장소 Settings → Actions → General → Workflow permissions에서 **Read and write permissions**를 선택합니다.
3. **첫 데이터 생성**: Actions 탭 → "종목 대시보드 데이터 갱신" → **Run workflow** 실행. 끝나면 `public/common/macro.json`, `public/stocks.json`, `public/data/*.json`이 실제 데이터로 바뀝니다. 검색 기능은 `macro.json`이 있어야 경제지표까지 나옵니다. 업로드 직후에는 데모 데이터가 들어 있습니다.
4. **Vercel 연결**: Vercel → Add New → Project → 이 저장소를 Import하고, 설정은 그대로 둔 채 Deploy합니다. `public/` 폴더는 정적 페이지로, `api/analyze.py`(Python)와 `api/news.js`(Node)는 서버리스 함수로 배포됩니다. Vercel이 루트의 `requirements.txt`로 Python 패키지를 설치합니다.

이후에는 매 거래일 자동으로 갱신됩니다.

## 경제지표 (`config.json` → `macro`)

| source | 설명 | 필수 항목 |
|---|---|---|
| `yahoo` | Yahoo Finance 티커 | `symbol` (예: `^VIX`, `GC=F`) |
| `fred` | FRED 시리즈 (API 키 불필요) | `symbol` (예: `DGS2`, `BAMLH0A0HYM2`) |
| `cboe_pcr` | CBOE 주식 풋콜비율(PCCE). 날짜별 페이지에서 읽어 `data/pcce.csv`에 누적 | - |
| `breadth` | S&P500 구성종목 중 이동평균선 위 종목 비율 (S5TH=200, S5FI=50) | `ma` |
| `derived` | 두 지표의 비율(`ratio`)·차이(`diff`) | `op`, `a`, `b` (다른 지표의 key) |

- `kind`: 금리·스프레드·비율처럼 수준이 의미 있는 지표는 `level`(전일 대비 변화폭), 가격은 `price`(변화율)
- TradingView 티커 대응: DXY→`DX-Y.NYB`, XAUUSD→`GC=F`(선물), US30Y→`^TYX`, US10Y→`^TNX`, US02Y→FRED `DGS2`, NAS100→`NQ=F`, CL1!→`CL=F`, BTCUSDT→`BTC-USD`, USDJPY→`JPY=X`, KOSPI200→`^KS200`
- 주의: FRED는 하루 늦게 반영되고, 하이일드 스프레드는 최근 3년치만 제공됩니다. PCCE는 CBOE 웹페이지 구조가 바뀌면 수집이 멈출 수 있습니다(로그에 경고 표시). S5TH/S5FI는 현재 구성종목 기준으로 계산하므로 TradingView 값과 약간 다를 수 있습니다.

## 옵션 (`config.json` → `options`)

기초자산의 근월 만기 N개(`expiries`, 기본 6)에 대해, 현재가 ±`strike_band`(기본 30%) 범위 행사가의 콜·풋 미결제약정, 거래량, IV를 보여줍니다. 만기별 풋콜비율, Max Pain, ATM IV도 함께 표시합니다.
- Yahoo Finance는 **미국 상장 종목만** 옵션을 제공합니다. 국내 종목이면 이 섹션은 비어 있습니다.
- 미결제약정은 OCC가 매일 아침 집계하는 전 거래일 기준 값입니다.

## 다음 거래일 예측 (`api/_lib/forecast.py`)

| 구분 | 내용 |
|---|---|
| 기술적 신호 (실무) | Supertrend(10,3), MACD(12,26,9), ADX(14), 볼린저밴드(20,2), 일목균형표, RSI(14) |
| 가격 범위 (80% 구간) | ATR 밴드(±1 ATR), GJR-GARCH(1,1)-t, Chronos-2(VIX·SOX·10년물·달러 공변량), 둘의 평균 앙상블, 피벗 포인트(참고선) |
| 방향 확률 | LightGBM(scikit-learn 불필요). 수익률·기술지표·거시지표 특징, 20거래일마다 재학습 |
| 성적표 | 최근 60거래일 워크포워드(그날까지의 정보만 사용): 구간 적중률, 중앙값 오차 vs 랜덤워크, 방향 적중률, Brier |
| 예측 로그 | `data/forecast_log.csv`에 매일 저장, 다음 날 실제 종가로 채점 |

- Chronos-2(약 1.2억 파라미터)는 Hugging Face에서 처음 한 번 내려받아 Actions 캐시에 보관하고 CPU로 실행합니다. 끄려면 `config.json`의 `forecast.chronos`를 `false`로 바꾸세요.
- 데이터 기간: 5년 일봉.

## 공매도 (FINRA, 무료·비상업적 이용)

- **일별 공매도 거래 비율:** FINRA Daily Short Sale Volume 파일(`cdn.finra.org/equity/regsho/daily/CNMSshvolYYYYMMDD.txt`)에서 대상 종목만 뽑아 `data/short_volume.csv`에 누적합니다. 장외(TRF/ADF) 보고분 기준이라 거래소 체결분이 빠져 있고, 잔고가 아니라 그날 거래 중 공매도 비중입니다.
- **공매도 잔고:** FINRA Equity Short Interest API에서 월 2회(15일·월말 결제일) 값을 가져옵니다. 유통주식 대비 비율은 Yahoo의 현재 유통주식 수로 나눈 근사치이고, ETF는 유통주식 정보가 없어 비율이 비어 있을 수 있습니다.
- 미국 시장에는 '일별 공매도 잔고' 공시가 없습니다.

## 키워드 뉴스

- 대시보드에서 키워드를 입력하면 `api/news.js`(Vercel 서버리스 함수)가 Google News RSS를 검색합니다. 별도 키나 설정이 필요 없습니다.
- `config.json`의 `news_keywords`는 버튼으로 표시되고, 매일 미리 수집해 둡니다. 실시간 검색이 실패하면 이 수집본을 보여줍니다.
- 로컬 `python -m http.server`로 열면 실시간 검색은 동작하지 않습니다. 로컬에서 시험하려면 `npx vercel dev`를 쓰세요.

## 로컬 실행

```bash
pip install -r requirements-batch.txt
python scripts/fetch_data.py                 # config.json 기준
python scripts/fetch_data.py --only IREN     # 일부 종목만
python scripts/fetch_data.py --demo          # 네트워크 없이 합성 데이터
npx vercel dev                               # http://localhost:3000 (검색·뉴스 함수 포함)
```

## 참고

- 데이터는 Yahoo Finance 비공식 API(yfinance)를 씁니다. 가끔 조회가 실패하거나 지연될 수 있습니다.
- 전망 섹션은 이동평균, RSI, 변동성, 애널리스트 목표가를 자동으로 정리한 것이며 투자 권유가 아닙니다.
- GitHub Actions의 cron은 수 분에서 수십 분 늦게 실행될 수 있습니다.
