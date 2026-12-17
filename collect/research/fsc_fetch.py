"""금융위원회_주식시세정보 V2 전 기간 받기 → 비공개 dr-lab `fsc/` 에만 저장 (동령 12/17 18:14 승인).
- 평일마다 basDt 하루치 전 종목(한 번에 4,000줄, 모자라면 다음 페이지).
- 1년치를 다 받으면 dr-lab에 `fsc/fsc_YYYY.csv.gz` + `fsc/manifest.json`(날짜별 건수)을 한 커밋으로 씀(Git Data API, DRLAB_TOKEN).
- 공개 로그에는 연도·날짜 건수·오류 종류만. 종목명·가격·거래대금 등 자료는 한 줄도 찍지 않음.
- 키·토큰은 찍지 않음. requests 예외는 종류 이름만.
- 원자료는 공공누리 4유형 → 공개 dr-data·Actions 아티팩트에 남기지 않음.
사용: python fsc_fetch.py 2020-2026"""
import base64, csv, datetime as dt, gzip, io, json, os, sys, time
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
T = os.environ.get("DRLAB_TOKEN", "").strip()
URL = "https://apis.data.go.kr/1160100/GetStockSecuritiesInfoService_V2/getStockPriceInfo_V2"
COLS = ["basDt", "srtnCd", "isinCd", "itmsNm", "mrktCtg", "mkp", "hipr", "lopr", "clpr", "vs", "fltRt", "trqu", "trPrc", "lstgStCnt", "mrktTotAmt"]
GH = "https://api.github.com/repos/kdryeo4039-lang/dr-lab"
GHH = {"Authorization": "Bearer " + T, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "dr-fsc"}
PER = int(os.environ.get("FSC_PER", "4000"))


def page(day, no):
    """(items, totalCount) 또는 (None, '오류 종류')"""
    q = {"serviceKey": K, "resultType": "json", "numOfRows": PER, "pageNo": no, "basDt": day}
    for tries in range(4):
        try:
            r = requests.get(URL, params=q, timeout=90)
        except Exception as e:  # noqa — 종류 이름만
            err = f"예외 {type(e).__name__}"
        else:
            if r.status_code == 200:
                try:
                    j = r.json()
                    b = j["response"]["body"]
                    code = j["response"]["header"].get("resultCode")
                    if code != "00":
                        err = f"결과코드 {code}"
                    else:
                        it = (b.get("items") or {}).get("item") or []
                        if isinstance(it, dict):
                            it = [it]
                        return it, int(b.get("totalCount") or 0)
                except Exception as e:  # noqa
                    err = f"형식 {type(e).__name__}"
            else:
                err = f"HTTP {r.status_code}"
        time.sleep(5 * (tries + 1))
    return None, err


def day_rows(day):
    it, n = page(day, 1)
    if it is None:
        return None, n
    rows = list(it)
    no = 1
    while len(rows) < n:
        no += 1
        more, _ = page(day, no)
        if more is None or not more:
            return None, f"페이지 {no} 실패"
        rows += more
    return rows, None


def gh(method, path, **kw):
    for tries in range(4):
        try:
            r = requests.request(method, GH + path, headers=GHH, timeout=120, **kw)
            if r.status_code < 300:
                return r.json()
            err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa
            err = type(e).__name__
        time.sleep(5 * (tries + 1))
    raise RuntimeError(f"dr-lab 쓰기 실패: {method} {path.split('?')[0]} {err}")


def get_manifest():
    try:
        r = requests.get(GH + "/contents/fsc/manifest.json", headers=GHH, timeout=60)
        if r.status_code == 200:
            return json.loads(base64.b64decode(r.json()["content"]))
    except Exception:  # noqa
        pass
    return {"source": "금융위원회_주식시세정보 V2 getStockPriceInfo_V2 (공공데이터포털, 공공누리 4유형)", "cols": COLS, "days": {}}


def commit(files, msg):
    """files: {path: bytes} → dr-lab main 한 커밋"""
    ref = gh("GET", "/git/ref/heads/main")
    base = ref["object"]["sha"]
    base_tree = gh("GET", f"/git/commits/{base}")["tree"]["sha"]
    tree = []
    for p, data in files.items():
        b = gh("POST", "/git/blobs", json={"content": base64.b64encode(data).decode(), "encoding": "base64"})
        tree.append({"path": p, "mode": "100644", "type": "blob", "sha": b["sha"]})
    t = gh("POST", "/git/trees", json={"base_tree": base_tree, "tree": tree})
    c = gh("POST", "/git/commits", json={"message": msg, "tree": t["sha"], "parents": [base]})
    gh("PATCH", "/git/refs/heads/main", json={"sha": c["sha"]})


def year(y, man):
    have = man.get("years", {}).get(str(y))
    if have and have.get("errDays") == 0 and y < dt.date.today().year:
        print(f"[{y}] 이미 받음(실패 0) — 건너뜀", flush=True)
        return
    d = dt.date(y, 1, 1)
    end = min(dt.date(y, 12, 31), dt.date.today())
    days = []
    while d <= end:
        if d.weekday() < 5:
            days.append(d.strftime("%Y%m%d"))
        d += dt.timedelta(days=1)
    W = int(os.environ.get("FSC_W", "1"))
    got = {}
    with ThreadPoolExecutor(W) as ex:
        futs = {ex.submit(day_rows, s): s for s in days}
        for i, f in enumerate(as_completed(futs), 1):
            got[futs[f]] = f.result()
            if i % 40 == 0:
                print(f"  {y}: {i}/{len(days)}일 처리, {time.time() - T0:.0f}초", flush=True)
    bad = [s for s in days if got[s][0] is None]
    if bad:
        print(f"  {y}: 실패 {len(bad)}일 한 번 더(하나씩)", flush=True)
        for s in bad:
            got[s] = day_rows(s)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLS)
    nday = nrow = nerr = 0
    for s in days:
        rows, err = got[s]
        if rows is None:
            man["days"][s] = "err"
            nerr += 1
            print(f"  {s} 실패: {err}", flush=True)
        else:
            man["days"][s] = len(rows)
            if rows:
                nday += 1
                nrow += len(rows)
                for x in rows:
                    w.writerow([x.get(c, "") for c in COLS])
    raw = buf.getvalue().encode("utf-8")
    gz = gzip.compress(raw, 9)
    print(f"[{y}] 거래일 {nday}, 줄 {nrow}, 실패 날짜 {nerr}, 압축 전 {len(raw)/1e6:.1f}MB, gz {len(gz)/1e6:.1f}MB, {time.time() - T0:.0f}초", flush=True)
    man["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    man.setdefault("years", {})[str(y)] = {"tradingDays": nday, "rows": nrow, "errDays": nerr, "gzBytes": len(gz)}
    commit({f"fsc/fsc_{y}.csv.gz": gz, "fsc/manifest.json": json.dumps(man, ensure_ascii=False, indent=1).encode()},
           f"fsc: 금융위 주식시세 {y} (거래일 {nday}, 줄 {nrow}, 실패 {nerr})")
    print(f"[{y}] dr-lab 저장 완료", flush=True)


T0 = time.time()


def timing():
    """한 날짜를 페이지 크기별로 시간만 잼 (자료 안 찍음)"""
    global PER
    for per in (500, 1000, 4000):
        PER = per
        t = time.time()
        rows, err = day_rows("20200102")
        print(f"[시간] numOfRows {per}: {time.time() - t:.1f}초, 줄 {len(rows) if rows else 0}, 오류 {err}", flush=True)


def main():
    print(f"[키] {'있음' if K else '없음'}, 길이 {len(K)} / [dr-lab 토큰] {'있음' if T else '없음'}", flush=True)
    if not K or not T:
        sys.exit(1)
    if len(sys.argv) > 1 and sys.argv[1] == "time":
        timing()
        return
    a, _, b = (sys.argv[1] if len(sys.argv) > 1 else "2020-2026").partition("-")
    y0, y1 = int(a), int(b or a)
    man = get_manifest()
    for y in range(y0, y1 + 1):
        year(y, man)


main()
