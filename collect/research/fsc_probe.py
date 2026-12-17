"""금융위원회_주식시세정보 시험 호출 (동령 12/16 20:10 승인, 12/17 18:00 고침). 저장 안 함, 로그만.
고친 점 (12/17): ① 200이 아니거나 형식이 다르면 응답 본문 앞 200자(키는 *** 로 가림)
② 주소 3가지 비교: V2(/service 없음), V2(/service 있음), V2 아님(/service/GetStockSecuritiesInfoService/getStockPriceInfo)
③ requests 예외는 종류 이름만 (접속 오류 문구에 serviceKey 든 주소가 나올 수 있음)
시험: 주소별 2020-01-02 → 첫 성공 주소로 2019-12-30 / 2021-01-04 삼성전자 / 최근.
키 값은 찍지 않음('있음/길이'만). 원자료는 공공누리 4유형 → 저장하지 않음."""
import os
import urllib.parse
import requests

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
B = "https://apis.data.go.kr/1160100/"
URLS = [("V2, /service 없음", B + "GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"),
        ("V2, /service 있음", B + "service/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"),
        ("V2 아님", B + "service/GetStockSecuritiesInfoService/getStockPriceInfo")]
HIDE = [x for x in {K, urllib.parse.quote(K, safe=""), urllib.parse.quote_plus(K)} if x]


def mask(t):
    for h in HIDE:
        t = t.replace(h, "***")
    return t


def call(url, **p):
    """(HTTP, json 또는 None, 문제 설명 또는 None)"""
    q = {"serviceKey": K, "resultType": "json", "numOfRows": 1, "pageNo": 1}
    q.update(p)
    try:
        r = requests.get(url, params=q, timeout=60)
    except Exception as e:  # noqa — 예외 문구에 주소가 나올 수 있어 종류 이름만
        return None, None, f"예외 {type(e).__name__}"
    head = mask(r.text[:200])
    try:
        j = r.json()
    except Exception:
        return r.status_code, None, f"JSON 아님, 본문 앞 200자 {head!r}"
    if r.status_code != 200 or "response" not in j:
        return r.status_code, None, f"본문 앞 200자 {head!r}"
    return r.status_code, j, None


def body(j):
    b = j.get("response", {}).get("body", {})
    items = (b.get("items") or {}).get("item") or []
    if isinstance(items, dict):
        items = [items]
    return b.get("totalCount"), items


def hdr(j):
    h = j.get("response", {}).get("header") or {}
    return f"결과코드 {h.get('resultCode')} {h.get('resultMsg')}"


def main():
    print(f"[키] {'있음' if K else '없음'}, 길이 {len(K)}", flush=True)
    if not K:
        return
    ok = None
    for name, u in URLS:
        s, j, err = call(u, basDt="20200102")
        if err:
            print(f"[주소 {name}] HTTP {s}, {err}")
        else:
            n, it = body(j)
            print(f"[주소 {name}] HTTP {s}, {hdr(j)}, 2020-01-02 전체 건수 {n}")
            if it:
                print(f"    항목 이름: {sorted(it[0].keys())}")
            ok = ok or (name, u)
    if not ok:
        print("[결론] 세 주소 모두 실패 — 위 본문으로 원인 판단")
        return
    name, u = ok
    print(f"[이후 시험 주소] {name}")
    s, j, err = call(u, basDt="20191230")
    print(f"[① 2019-12-30] HTTP {s}, " + (err or f"{hdr(j)}, 전체 건수 {body(j)[0]}"))
    s, j, err = call(u, basDt="20210104", likeSrtnCd="005930", numOfRows=5)
    if err:
        print(f"[② 2021-01-04 삼성전자] HTTP {s}, {err}")
    else:
        n, it = body(j)
        for x in it:
            print(f"[② 2021-01-04] {x.get('srtnCd')} {x.get('itmsNm')} {x.get('mrktCtg')} 종가 {x.get('clpr')} 거래량 {x.get('trqu')} 거래대금 {x.get('trPrc')} 상장주식수 {x.get('lstgStCnt')} 시총 {x.get('mrktTotAmt')}")
        if not it:
            print(f"[② 2021-01-04] 0줄 (전체 {n})")
    s, j, err = call(u, beginBasDt="20261201", likeSrtnCd="005930", numOfRows=30)
    if err:
        print(f"[③ 최근] HTTP {s}, {err}")
        return
    ds = sorted({x.get("basDt") for x in body(j)[1]})
    print(f"[③ 최근] 12/01 이후 삼성전자 {len(ds)}일, 가장 최근 {ds[-1] if ds else '없음'}")
    if ds:
        s2, j2, err2 = call(u, basDt=ds[-1])
        print(f"    {ds[-1]} 전 종목 건수 " + (err2 or str(body(j2)[0])))


main()
