"""estate_macro.json 점검 출력 (시험 실행 로그에서 보려고)."""
import json, os
d = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "data", "estate_macro_hist.json"), encoding="utf-8"))
small = {"updated": d["updated"], "pickCheck": d.get("pickCheck"), "rates": d["rates"], "unsoldNat": d.get("unsoldNat"), "summary": {c: d["summary"][c] for c in ("11680", "41135", "50110", "29155", "36110")}}
print("SAMPLE " + json.dumps(small, ensure_ascii=False))
for c, x in d["summary"].items():
    u = x.get("unsold") or {}
    print("U", x["name"], u.get("loc"), (u.get("l") or {}).get("now"), u.get("sidoNm"), (u.get("sido") or {}).get("now"))
print("size", os.path.getsize(os.path.join(os.path.dirname(__file__), "..", "..", "data", "estate_macro_hist.json")))
