"""노라무 숫자 재현 확인용 — 신용공여 잔고·증시자금 2026-03-01~04-30만 받아 dr-lab에 씀 (동령 12/21 13:52 승인).
공공누리 4유형: 값은 dr-lab(비공개)에만. 로그에는 건수·날짜 범위만. 키는 찍지 않음. 호출은 차례로."""
import base64, csv, io, os, time
import requests

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
T = os.environ.get("DRLAB_TOKEN", "").strip()
B = "https://apis.data.go.kr/1160100/service/GetKofiaStatisticsInfoService/"
GH = "https://api.github.com/repos/kdryeo4039-lang/dr-lab"
GHH = {"Authorization": f"Bearer {T}", "Accept": "application/vnd.github+json"}
OPS = {"credit": "getGrantingOfCreditBalanceInfo", "capital": "getSecuritiesMarketTotalCapitalInfo"}
BEGIN, END = "20260301", "20260430"


def fetch(op):
    for t in range(6):
        try:
            r = requests.get(B + op, params={"serviceKey": K, "resultType": "json", "numOfRows": 200, "pageNo": 1,
                                             "beginBasDt": BEGIN, "endBasDt": END}, timeout=60)
            j = r.json()
            body = j["response"]["body"]
            items = (body.get("items") or {}).get("item") or []
            if isinstance(items, dict): items = [items]
            return items, body.get("totalCount")
        except Exception as e:  # noqa
            print(f"  {op}: 다시 시도 {t+1} ({type(e).__name__})"); time.sleep(5)
    raise SystemExit(f"{op}: 받기 실패")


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
    raise RuntimeError(f"dr-lab 쓰기 실패: {err}")


files = {}
for name, op in OPS.items():
    items, tot = fetch(op)
    items.sort(key=lambda x: str(x.get("basDt")))
    cols = sorted({k for x in items for k in x})
    s = io.StringIO(); w = csv.DictWriter(s, fieldnames=cols); w.writeheader(); w.writerows(items)
    files[f"offprice/kofia_{name}_2026-03_04.csv"] = s.getvalue().encode("utf-8")
    ds = [str(x.get("basDt")) for x in items]
    print(f"{name}: {len(items)}건 (전체 {tot}), {ds[0] if ds else '-'} ~ {ds[-1] if ds else '-'}")
    time.sleep(1)
files["offprice/README.md"] = ("금투협 종합통계(금융위원회_금융투자협회종합통계정보, 공공데이터포털, 공공누리 4유형) — 재배포 금지, dr-lab에만.\n"
                               "2026-03-01~04-30, 노라무 숫자 재현 확인용(동령 12/21 승인). 받은 그대로.\n").encode("utf-8")
ref = gh("GET", "/git/ref/heads/main"); base = ref["object"]["sha"]
bt = gh("GET", f"/git/commits/{base}")["tree"]["sha"]
tree = [{"path": p, "mode": "100644", "type": "blob",
         "sha": gh("POST", "/git/blobs", json={"content": base64.b64encode(d).decode(), "encoding": "base64"})["sha"]} for p, d in files.items()]
t = gh("POST", "/git/trees", json={"base_tree": bt, "tree": tree})
c = gh("POST", "/git/commits", json={"message": "금투협 신용공여·증시자금 2026-03~04 (노라무 숫자 재현 확인, 동령 12/21 승인)", "tree": t["sha"], "parents": [base]})
gh("PATCH", "/git/refs/heads/main", json={"sha": c["sha"]})
print("dr-lab 커밋", c["sha"][:7])
