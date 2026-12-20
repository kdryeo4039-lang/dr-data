"""노라무 가격 밖 근거 전진 기록 — 자료가 받아지는지 프로브 (동령 12/20 21:37 승인: 1번만).
출력은 '있음/없음·건수·마지막 날짜'뿐. 값·원자료는 출력·저장하지 않음(공공누리 4유형).
키 값은 찍지 않음. 예외는 종류 이름만. 호출은 하나씩 차례로(동시 호출 없음).
KRX 쪽(종목별 신용, 외국인·프로그램 수급)은 키가 없어 호출하지 않음."""
import datetime as dt
import os
import time
import urllib.parse
import requests

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
EK = os.environ.get("ECOS_KEY", "").strip()
HIDE = [x for x in {K, EK, urllib.parse.quote(K, safe=""), urllib.parse.quote_plus(K)} if x]
B = "https://apis.data.go.kr/1160100/"
TODAY = dt.date.today()
BEGIN = (TODAY - dt.timedelta(days=21)).strftime("%Y%m%d")


def mask(t):
    for h in HIDE:
        t = t.replace(h, "***")
    return t


def gov(label, paths, **p):
    for path in paths:
        q = {"serviceKey": K, "resultType": "json", "numOfRows": 100, "pageNo": 1, "beginBasDt": BEGIN}
        q.update(p)
        try:
            r = requests.get(B + path, params=q, timeout=60)
        except Exception as e:  # noqa
            print(f"  {label} [{path.split('/')[0]}]: 예외 {type(e).__name__}"); continue
        try:
            j = r.json()
        except Exception:
            print(f"  {label} [{path}]: HTTP {r.status_code}, JSON 아님 (앞 160자 {mask(r.text[:160])!r})"); continue
        if r.status_code != 200 or "response" not in j:
            print(f"  {label} [{path}]: HTTP {r.status_code}, 본문 앞 160자 {mask(r.text[:160])!r}"); continue
        body = (j.get("response") or {}).get("body") or {}
        head = (j.get("response") or {}).get("header") or {}
        items = (body.get("items") or {}).get("item") or []
        if isinstance(items, dict): items = [items]
        dates = sorted({str(x.get("basDt")) for x in items if x.get("basDt")})
        print(f"  {label} [{path}]: HTTP {r.status_code}, 결과코드 {head.get('resultCode')}, 전체 {body.get('totalCount')}건, "
              f"이번 쪽 {len(items)}건, 날짜 {len(dates)}개, 마지막 {dates[-1] if dates else '-'}")
        if items:
            print(f"    칸 이름: {sorted(items[0].keys())}")
            return items
        time.sleep(1)
    return []


def ecos(label, code, item, cyc="D"):
    if not EK:
        print(f"  {label}: ECOS_KEY 없음"); return
    s = (TODAY - dt.timedelta(days=21)).strftime("%Y%m%d"); e = TODAY.strftime("%Y%m%d")
    u = f"https://ecos.bok.or.kr/api/StatisticSearch/{EK}/json/kr/1/100/{code}/{cyc}/{s}/{e}/{item}"
    try:
        j = requests.get(u, timeout=60).json()
    except Exception as ex:  # noqa
        print(f"  {label}: 예외 {type(ex).__name__}"); return
    rows = (j.get("StatisticSearch") or {}).get("row", [])
    if not rows:
        print(f"  {label} ({code}/{item}): 없음 — {mask(str(j)[:120])}"); return
    print(f"  {label} ({code}/{item}): 있음 {len(rows)}건, 마지막 {rows[-1].get('TIME')}")


print("DATA_GO_KR_KEY", "있음" if K else "없음", f"(길이 {len(K)})", "/ ECOS_KEY", "있음" if EK else "없음")
print(f"기간 {BEGIN} ~ {TODAY:%Y%m%d}")

print("\n대조: 이미 되는 금융위 주식시세 V2 (접속 자체가 되는지)")
gov("대조 주식시세 V2", ["GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"], numOfRows=1, likeSrtnCd="005930")
time.sleep(1)

print("\nN1·N2 금융투자협회 종합통계 (15094809)")
for lab, op in (("N1 신용공여 잔고", "getGrantingOfCreditBalanceInfo"), ("N2 증시자금(예탁금)", "getSecuritiesMarketTotalCapitalInfo")):
    gov(lab, [f"GetKofiaStatisticsInfoService/{op}", f"service/GetKofiaStatisticsInfoService/{op}"])
    time.sleep(1)

print("\nN3 증권상품시세 (15094806) — 레버리지·인버스 이름 수만 셈")
it = gov("N3 ETF 시세", ["GetSecuritiesProductInfoService_V3/getETFPriceInfo_V3", "GetSecuritiesProductInfoService_V3/getETFPriceInfo"],
         numOfRows=1000, beginBasDt=TODAY.strftime("%Y%m%d"))
if not it:
    it = gov("N3 ETF 시세(최근 영업일)", ["GetSecuritiesProductInfoService_V3/getETFPriceInfo_V3", "GetSecuritiesProductInfoService_V3/getETFPriceInfo"],
             numOfRows=1000, beginBasDt=(TODAY - dt.timedelta(days=4)).strftime("%Y%m%d"))
if it:
    names = [str(x.get("itmsNm", "")) for x in it]
    print(f"    이름에 '레버리지' {sum('레버리지' in n for n in names)}개, '인버스' {sum('인버스' in n for n in names)}개 (이번 쪽 기준)")
time.sleep(1)
gov("N3 ETN 시세", ["GetSecuritiesProductInfoService_V3/getETNPriceInfo_V3", "GetSecuritiesProductInfoService_V3/getETNPriceInfo"], numOfRows=10)

print("\nN4·N5 ECOS")
ecos("N4 원/달러 매매기준율", "731Y001", "0000001")
ecos("N5 국고채 3년", "817Y002", "010200000")
ecos("N5 기준금리", "722Y001", "0101000")

print("\nN8 거래대금: 금융위 주식시세 V2 — 이미 받는 중(dr-lab fsc/), 이번 프로브에서 호출 안 함")
print("N1-b 종목별 신용 · N6 외국인 현물·선물 · N9 프로그램 매매: KRX 쪽, 키 없음 → 호출 안 함")
print("N7 심리: 커뮤니티 글 수집 안 함 / N10 재료 달력: 자료 없음")
