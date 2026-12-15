"""R-ONE·ECOS 항목·지역 코드와 실제 값 모양 확인 (한 번만 쓰는 시험)."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common
import requests
RK = os.environ.get("RONE_KEY", "").strip(); EK = os.environ.get("ECOS_KEY", "").strip()
R = "https://www.reb.or.kr/r-one/openapi/"
def rone(ep, **p):
    p.update({"KEY": RK, "Type": "json"})
    try: j = requests.get(R + ep, params=p, timeout=60).json()
    except Exception as e: print("FAIL", ep, e.__class__.__name__); return []
    for v in j.values():
        if isinstance(v, list):
            for part in v:
                if "row" in part: return part["row"]
    print("  raw", json.dumps(j, ensure_ascii=False)[:300]); return []
T = {"wk_sale": ("T244183132827305", "WK"), "wk_jeon": ("T247713133046872", "WK"),
     "unsold": ("T237973129847263", "MM"), "jr_ratio": ("A_2024_00073", "MM"), "m_sale": ("A_2024_00045", "MM")}
for nm, (sid, cyc) in T.items():
    print("=====", nm, sid)
    it = rone("SttsApiTblItm.do", STATBL_ID=sid, pSize=1000)
    print(" items", len(it), json.dumps(it[:6], ensure_ascii=False)[:900])
    d = rone("SttsApiTblData.do", STATBL_ID=sid, DTACYCLE_CD=cyc, START_WRTTIME="202611" if cyc == "MM" else "20261201", pSize=1000)
    print(" data", len(d))
    if d: print(" keys", list(d[0].keys()))
    seen = {}
    for r in d:
        k = (r.get("CLS_ID"), r.get("CLS_NM"), r.get("CLS_FULLNM"))
        seen.setdefault(k, []).append((r.get("WRTTIME_IDTFR_ID") or r.get("WRTTIME_DESC"), r.get("ITM_NM"), r.get("DTA_VAL")))
    for k, v in list(seen.items())[:80]:
        print("  ", k, v[:3])
def ecos(path):
    try: return requests.get(f"https://ecos.bok.or.kr/api/{path}", timeout=60).json()
    except Exception as e: print("ECOS FAIL", e.__class__.__name__); return {}
for code in ("121Y006", "151Y005"):
    for it in (ecos(f"StatisticItemList/{EK}/json/kr/1/400/{code}").get("StatisticItemList") or {}).get("row", []):
        if it.get("CYCLE") == "M": print("   ", code, it.get("GRP_NAME"), it.get("ITEM_CODE"), it.get("ITEM_NAME"), it.get("END_TIME"))
j = ecos(f"StatisticSearch/{EK}/json/kr/1/5/722Y001/M/202606/202612/0101000")
print(json.dumps(j, ensure_ascii=False)[:700])
