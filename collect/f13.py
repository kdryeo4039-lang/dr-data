"""13F: 지정한 운용사의 최근 두 분기 보유 종목 비교 (SEC EDGAR, 키 없음).
신규 = 직전 분기에 없던 종목 · 증량 = 평가액 1.5배 이상 · 정리 = 이번 분기에 사라진 종목.
회사명은 공시 원문 그대로 (13F에는 티커가 없음)."""
import re, time, traceback
from common import get, save

# 이름 · CIK (못 찾으면 이름으로 EDGAR 검색)
MANAGERS = [
    ("엔비디아", "0001045810"),
    ("버크셔 해서웨이", "0001067983"),
    ("레오폴드 (Situational Awareness)", None, "Situational Awareness"),
    ("스콘 (Scion, 마이클 버리)", "0001649339"),
    ("퍼싱 스퀘어 (빌 애크먼)", "0001336528"),
    ("듀케인 (드러켄밀러)", "0001536411"),
]
H = {"User-Agent": "DRDesk Personal Research drdesk.collector@gmail.com", "Accept": "application/json,text/xml,*/*"}


def find_cik(name):
    t = get("https://efts.sec.gov/LATEST/search-index", params={"keysTyped": name}, headers=H, as_json=True)
    for h in t.get("hits", {}).get("hits", []):
        src = h.get("_source", {})
        if src.get("entity") and name.lower() in src["entity"].lower():
            return str(h.get("_id")).zfill(10)
    raise RuntimeError("CIK 못 찾음: " + name)


def holdings(cik, acc):
    acc_nd = acc.replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_nd}/"
    idx = get(base + "index.json", headers=H, as_json=True)
    xmls = [i["name"] for i in idx["directory"]["item"] if i["name"].lower().endswith(".xml") and "primary_doc" not in i["name"].lower()]
    agg = {}
    for x in xmls:
        t = get(base + x, headers=H)
        if "infoTable" not in t:
            continue
        def tag(block, name):
            m = re.search(r"<(?:\w+:)?" + name + r"\b[^>]*>([^<]*)</", block)
            return m.group(1).strip() if m else ""
        for block in re.findall(r"<(?:\w+:)?infoTable\b[^>]*>(.*?)</(?:\w+:)?infoTable>", t, re.S):
            name, cusip, pc = tag(block, "nameOfIssuer"), tag(block, "cusip"), tag(block, "putCall")
            val = float(tag(block, "value") or 0)
            # 같은 종목의 주식·콜·풋은 하나로 합침 (EPT와 같은 방식)
            a = agg.setdefault(cusip, {"name": name, "value": 0.0, "opt": set()})
            a["value"] += val
            if pc:
                a["opt"].add({"put": "풋", "call": "콜"}.get(pc.lower(), pc))
        break
    # 일부 운용사는 아직 천 달러 단위로 냄 → 값이 지나치게 작으면 ×1000
    if agg and sum(v["value"] for v in agg.values()) / len(agg) < 2e6:  # 평균 보유액 200만 달러 미만 = 천 달러 단위
        for v in agg.values():
            v["value"] *= 1000
    for v in agg.values():
        if v["opt"]:
            v["name"] += " (" + "·".join(sorted(v["opt"])) + " 포함)"
        del v["opt"]
    return agg


def manager(m):
    name, cik = m[0], m[1]
    if not cik:
        cik = find_cik(m[2])
    sub = get(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=H, as_json=True)
    r = sub["filings"]["recent"]
    fil = [(r["accessionNumber"][i], r["reportDate"][i], r["filingDate"][i]) for i in range(len(r["form"])) if r["form"][i] in ("13F-HR", "13F-HR/A")]
    # 같은 기준일은 최신 제출(정정 포함) 하나만
    seen, uniq = set(), []
    for f in fil:
        if f[1] not in seen:
            seen.add(f[1]); uniq.append(f)
    if len(uniq) < 1:
        raise RuntimeError("13F 없음")
    cur = holdings(cik, uniq[0][0]); time.sleep(0.3)
    prev = holdings(cik, uniq[1][0]) if len(uniq) > 1 else {}
    tot = sum(v["value"] for v in cur.values())
    # 2023년부터 value 단위가 달러 (그 전은 천 달러)
    new = sorted([{"name": v["name"], "value": v["value"]} for k, v in cur.items() if k not in prev], key=lambda x: -x["value"])
    inc = sorted([{"name": v["name"], "value": v["value"], "x": round(v["value"] / prev[k]["value"], 2)} for k, v in cur.items() if k in prev and prev[k]["value"] > 0 and v["value"] / prev[k]["value"] >= 1.5], key=lambda x: -x["value"])
    out = sorted([{"name": v["name"], "value": v["value"]} for k, v in prev.items() if k not in cur], key=lambda x: -x["value"])
    top = sorted([{"name": v["name"], "value": v["value"], "w": round(v["value"] / tot * 100, 1) if tot else 0} for v in cur.values()], key=lambda x: -x["value"])[:10]
    import datetime as dt
    stale = (dt.date.today() - dt.date.fromisoformat(uniq[0][1])).days > 200
    return {"name": name, "cik": cik, "stale": stale, "period": uniq[0][1], "filed": uniq[0][2], "prevPeriod": uniq[1][1] if len(uniq) > 1 else None,
            "count": len(cur), "total": tot, "new": new[:12], "inc": inc[:12], "out": out[:12], "top": top,
            "url": f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=13F-HR"}


def main():
    res, err = [], {}
    for m in MANAGERS:
        try:
            res.append(manager(m)); print("ok", m[0])
        except Exception as e:  # noqa: BLE001
            traceback.print_exc(); err[m[0]] = str(e)[:200]
        time.sleep(0.5)
    save("f13.json", {"managers": res, "errors": err})


if __name__ == "__main__":
    main()
