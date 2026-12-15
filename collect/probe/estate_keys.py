"""R-ONE·ECOS 키 확인 + 통계표 코드 찾기 (한 번만 쓰는 시험)."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # 로그에서 키 가리기
import requests

RK = os.environ.get("RONE_KEY", "").strip()
EK = os.environ.get("ECOS_KEY", "").strip()
print("RONE len", len(RK), "ECOS len", len(EK))
R = "https://www.reb.or.kr/r-one/openapi/"

import socket, subprocess
for h in ("www.reb.or.kr", "reb.or.kr", "ecos.bok.or.kr", "www.data.go.kr"):
    try: print("DNS", h, socket.gethostbyname(h))
    except Exception as e: print("DNS", h, "FAIL", e)
print(subprocess.run("dig +short www.reb.or.kr @8.8.8.8; dig +short www.reb.or.kr @1.1.1.1", shell=True, capture_output=True, text=True).stdout)

def rone(ep, **p):
    p.update({"KEY": RK, "Type": "json"})
    try:
        r = requests.get(R + ep, params=p, timeout=40)
    except Exception as e:
        print("RONE FAIL", type(e).__name__); return {}
    try:
        return r.json()
    except Exception:
        print("RONE non-json", r.status_code, r.text[:300]); return {}

def rows(j):
    for v in j.values():
        if isinstance(v, list):
            for part in v:
                if "head" in part: print("  head:", json.dumps(part["head"], ensure_ascii=False)[:300])
                if "row" in part: return part["row"]
    print("  raw:", json.dumps(j, ensure_ascii=False)[:400]); return []

print("===== R-ONE 통계표 목록")
allt = []
for i in range(1, 6):
    rs = rows(rone("SttsApiTbl.do", pIndex=i, pSize=1000))
    if not rs: break
    allt += rs
print("tables", len(allt))
kw = ("아파트", "전세가격", "매매가격", "주택가격", "미분양", "전세가율", "매매가격 대비")
for t in allt:
    nm = t.get("STATBL_NM", "")
    if any(k in nm for k in kw):
        print(" ", t.get("STATBL_ID"), t.get("DTACYCLE_CD"), nm, "|", t.get("LST_WRTTIME") or t.get("WRTTIME_END") or "")
if allt: print("keys:", list(allt[0].keys()))

print("===== ECOS")
def ecos(path):
    try: r = requests.get(f"https://ecos.bok.or.kr/api/{path}", timeout=40)
    except Exception as e: print("ECOS FAIL", type(e).__name__); return {}
    try: return r.json()
    except Exception: print("ECOS non-json", r.status_code, r.text[:300]); return {}
j = ecos(f"StatisticTableList/{EK}/json/kr/1/2000/")
lst = (j.get("StatisticTableList") or {}).get("row", [])
print("tables", len(lst), "" if lst else json.dumps(j, ensure_ascii=False)[:300])
for t in lst:
    nm = t.get("STAT_NAME", "")
    if any(k in nm for k in ("기준금리", "대출금리", "가계대출", "가계신용", "주택담보", "주택가격")):
        print(" ", t.get("STAT_CODE"), t.get("CYCLE"), nm)
for code in ("722Y001", "121Y006", "151Y005"):
    j = ecos(f"StatisticItemList/{EK}/json/kr/1/200/{code}")
    for it in (j.get("StatisticItemList") or {}).get("row", [])[:60]:
        print("   ", code, it.get("ITEM_CODE"), it.get("CYCLE"), it.get("ITEM_NAME"), it.get("START_TIME"), it.get("END_TIME"))
