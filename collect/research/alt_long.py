"""PREREG G 자료: 코인 긴 날짜별 종가 (Coin Metrics 커뮤니티 API, 키 없음) → 비공개 dr-lab `alt/`에만 저장 (동령 12/19 18:00 승인).
- 공개 로그에는 코인별 줄 수·첫 날·끝 날·오류 종류만. 가격은 찍지 않음.
- 이용 조건: Coin Metrics 커뮤니티 자료 CC BY-NC 4.0 → 공개 저장소·사이트에 올리지 않음(쓸지는 시험 통과 뒤 2번과 정함)."""
import base64, csv, io, json, os, sys, time
import requests

T = os.environ.get("DRLAB_TOKEN", "").strip()
GH = "https://api.github.com/repos/kdryeo4039-lang/dr-lab"
GHH = {"Authorization": "Bearer " + T, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "dr-alt"}
URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
ASSETS = ["btc", "eth", "xrp", "ltc", "doge", "ada", "link", "sol"]


def get(url, params=None):
    for tries in range(4):
        try:
            r = requests.get(url, params=params, timeout=90)
            if r.status_code == 200:
                return r.json(), None
            err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa
            err = f"예외 {type(e).__name__}"
        time.sleep(5 * (tries + 1))
    return None, err


def fetch(a):
    rows = []
    j, err = get(URL, {"assets": a, "metrics": "PriceUSD", "frequency": "1d", "start_time": "2009-01-01", "page_size": 10000})
    while j is not None:
        for x in j.get("data", []):
            if x.get("PriceUSD"):
                rows.append((x["time"][:10], x["PriceUSD"]))
        nxt = j.get("next_page_url")
        if not nxt:
            break
        j, err = get(nxt)
    return rows, (err if not rows else None)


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
    raise RuntimeError(f"dr-lab 쓰기 실패: {method} {err}")


def commit(files, msg):
    base = gh("GET", "/git/ref/heads/main")["object"]["sha"]
    bt = gh("GET", f"/git/commits/{base}")["tree"]["sha"]
    tree = [{"path": p, "mode": "100644", "type": "blob", "sha": gh("POST", "/git/blobs", json={"content": base64.b64encode(d).decode(), "encoding": "base64"})["sha"]} for p, d in files.items()]
    t = gh("POST", "/git/trees", json={"base_tree": bt, "tree": tree})
    c = gh("POST", "/git/commits", json={"message": msg, "tree": t["sha"], "parents": [base]})
    gh("PATCH", "/git/refs/heads/main", json={"sha": c["sha"]})


def main():
    print(f"[dr-lab 토큰] {'있음' if T else '없음'}", flush=True)
    if not T:
        sys.exit(1)
    files, info = {}, {}
    for a in ASSETS:
        rows, err = fetch(a)
        if err or not rows:
            print(f"[{a}] 실패: {err or '0줄'}", flush=True); info[a] = {"err": err or "0줄"}; continue
        buf = io.StringIO(); w = csv.writer(buf); w.writerow(["date", "price_usd"]); w.writerows(rows)
        files[f"alt/cm_{a}.csv"] = buf.getvalue().encode()
        info[a] = {"rows": len(rows), "first": rows[0][0], "last": rows[-1][0]}
        print(f"[{a}] {len(rows)}줄, {rows[0][0]} ~ {rows[-1][0]}", flush=True)
    files["alt/manifest.json"] = json.dumps({"source": "Coin Metrics Community API v4 asset-metrics PriceUSD 1d (CC BY-NC 4.0)", "assets": info}, ensure_ascii=False, indent=1).encode()
    commit(files, "alt: Coin Metrics 커뮤니티 코인 날짜별 종가 (PREREG G 자료)")
    print("[저장] dr-lab alt/ 완료", flush=True)


main()
