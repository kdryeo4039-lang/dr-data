"""금융위원회_주식시세정보 V2 시험 호출 (동령 12/16 20:10 승인). 저장 안 함, 로그만.
① 2020-01-02 하루치 전 종목 건수(+ 그 전날 2019-12-30 있는지)
② 2021-01-04 삼성전자 한 줄
③ 가장 최근 날짜
키 값은 찍지 않음('있음/길이'만). 원자료는 공공누리 4유형 → 공개 저장소에 저장하지 않음."""
import os
import requests

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
URLS = ["https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2",
        "https://apis.data.go.kr/1160100/service/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"]
URL = URLS[0]


def call(**p):
    q = {"serviceKey": K, "resultType": "json", "numOfRows": 1, "pageNo": 1}
    q.update(p)
    r = requests.get(URL, params=q, timeout=60)
    try:
        j = r.json()
        if r.status_code != 200 or "response" not in j:
            t = r.text[:200]
            return r.status_code, None, t.replace(K, "***") if K else t
    except Exception:
        return r.status_code, None, r.text[:200].replace(K, "***") if K else r.text[:200]
    return r.status_code, j, None


def body(j):
    b = (j or {}).get("response", {}).get("body", {})
    items = (b.get("items") or {}).get("item") or []
    if isinstance(items, dict):
        items = [items]
    return b.get("totalCount"), items


def main():
    global URL
    print(f"[키] {'있음' if K else '없음'}, 길이 {len(K)}", flush=True)
    if not K:
        return
    for u in URLS:
        URL = u
        s, j, err = call(basDt="20200102")
        print(f"[주소] {u.split('1160100/')[1]} → HTTP {s} {'' if not err else repr(err)}")
        if not err:
            break
    # ①
    for d in ("20191230", "20200102"):
        s, j, err = call(basDt=d)
        if err:
            print(f"[① {d}] HTTP {s}, 앞부분 {err!r}"); continue
        n, it = body(j)
        hdr = (j.get("response", {}).get("header") or {})
        print(f"[① {d}] HTTP {s}, 결과코드 {hdr.get('resultCode')} {hdr.get('resultMsg')}, 전체 건수 {n}")
        if it:
            print(f"    항목 이름: {sorted(it[0].keys())}")
    # ②
    s, j, err = call(basDt="20210104", likeSrtnCd="005930", numOfRows=5)
    if err:
        print(f"[② 2021-01-04 삼성전자] HTTP {s}, 앞부분 {err!r}")
    else:
        n, it = body(j)
        for x in it:
            print(f"[② 2021-01-04] {x.get('srtnCd')} {x.get('itmsNm')} {x.get('mrktCtg')} 종가 {x.get('clpr')} 거래량 {x.get('trqu')} 거래대금 {x.get('trPrc')} 상장주식수 {x.get('lstgStCnt')} 시총 {x.get('mrktTotAmt')}")
        if not it:
            print(f"[② 2021-01-04] 0줄 (전체 {n})")
    # ③
    s, j, err = call(beginBasDt="20261201", likeSrtnCd="005930", numOfRows=30)
    if err:
        print(f"[③ 최근] HTTP {s}, 앞부분 {err!r}")
    else:
        n, it = body(j)
        ds = sorted({x.get("basDt") for x in it})
        print(f"[③ 최근] 12/01 이후 삼성전자 {len(ds)}일, 가장 최근 {ds[-1] if ds else '없음'}")
        if ds:
            s2, j2, _ = call(basDt=ds[-1])
            n2, _ = body(j2)
            print(f"    {ds[-1]} 전 종목 건수 {n2}")


main()
