"""F2 0단계 (동령 12/16 19:51 승인): 실제 시총·거래대금 자료가 받아지는지만 시험. 결과(주가 흐름)는 안 봄.
① KRX 정보데이터시스템 전 종목 시세(종가·거래대금·시총·상장주식수)
② FinanceData marcap (GitHub 공개 저장소, 날짜별 시총·거래대금)
③ 네이버 증권 지금 시총(삼성전자·삼성전자우·SK하이닉스) + 코스피 전체 시총
로그에는 '받아짐/안 됨'과 줄 수·열 이름·한두 줄 예시만."""
import io, json, time, gzip
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
S = requests.Session(); S.headers.update(UA)


def show(tag, ok, msg):
    print(f"[{tag}] {'받아짐' if ok else '안 됨'} — {msg}", flush=True)


# ① KRX
def krx():
    try:
        r = S.post("https://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd",
                   data={"bld": "dbms/MDC/STAT/standard/MDCSTAT01501", "locale": "ko_KR", "mktId": "STK", "trdDd": "20071031", "share": "1", "money": "1", "csvxls_isNo": "false"},
                   headers={"Referer": "https://data.krx.co.kr/contents/MDC/MDI/mdiLoader/index.cmd?menuId=MDC0201020101"}, timeout=30)
        t = r.text[:300]
        try:
            j = r.json(); rows = j.get("OutBlock_1") or j.get("output") or []
        except Exception:
            rows = []
        if rows:
            show("① KRX", True, f"2007-10-31 코스피 {len(rows)}종목, 열 {list(rows[0])[:12]}, 예 {rows[0].get('ISU_ABBRV')} 거래대금 {rows[0].get('ACC_TRDVAL')} 시총 {rows[0].get('MKTCAP')}")
        else:
            show("① KRX", False, f"HTTP {r.status_code}, 앞부분: {t!r}")
    except Exception as e:  # noqa
        show("① KRX", False, repr(e)[:200])


# ② marcap
def marcap():
    tried = []
    try:
        api = S.get("https://api.github.com/repos/FinanceData/marcap", timeout=30)
        tried.append(f"저장소 API {api.status_code}")
        if api.ok:
            br = api.json().get("default_branch", "master")
            tree = S.get(f"https://api.github.com/repos/FinanceData/marcap/git/trees/{br}?recursive=1", timeout=30)
            names = [x["path"] for x in tree.json().get("tree", [])] if tree.ok else []
            cand = [p for p in names if "2007" in p][:5]
            tried.append(f"파일 {len(names)}개, 2007 후보 {cand}")
            for p in cand:
                u = f"https://raw.githubusercontent.com/FinanceData/marcap/{br}/{p}"
                rr = S.get(u, timeout=60)
                tried.append(f"{p} → {rr.status_code} {len(rr.content)}바이트")
                if rr.ok and len(rr.content) > 1000:
                    import pandas as pd
                    if p.endswith(".parquet"):
                        df = pd.read_parquet(io.BytesIO(rr.content))
                    else:
                        df = pd.read_csv(io.BytesIO(rr.content), compression="gzip" if p.endswith(".gz") else None, dtype=str, nrows=50000)
                    show("② marcap", True, f"{p}: {len(df)}줄, 열 {list(df.columns)[:15]}, 예 {df.iloc[0].to_dict()}")
                    return
    except Exception as e:  # noqa
        tried.append(repr(e)[:150])
    show("② marcap", False, " / ".join(tried))


# ③ 네이버
def naver():
    out = []
    ok = True
    for code in ("005930", "005935", "000660"):
        try:
            r = S.get(f"https://m.stock.naver.com/api/stock/{code}/integration", timeout=30)
            j = r.json(); info = {x.get("code"): x.get("value") for x in j.get("totalInfos", [])}
            out.append(f"{code}: 시총 {info.get('marketValue')} · 상장주식수 {info.get('listedStockCnt') or info.get('shareCount')}")
            if not info.get("marketValue"): ok = False
        except Exception as e:  # noqa
            out.append(f"{code}: {repr(e)[:80]}"); ok = False
    try:
        r = S.get("https://m.stock.naver.com/api/index/KOSPI/integration", timeout=30)
        j = r.json(); info = {x.get("code"): x.get("value") for x in j.get("totalInfos", [])}
        out.append(f"코스피 전체: {[(k, v) for k, v in info.items() if 'arket' in (k or '') or '시가' in str(k)][:4] or list(info.items())[:6]}")
    except Exception as e:  # noqa
        out.append(f"코스피 전체: {repr(e)[:80]}"); ok = False
    show("③ 네이버", ok, " | ".join(out))


if __name__ == "__main__":
    krx(); marcap(); naver()
