"""estate_macro.json 점검 출력 (시험 실행 로그에서 보려고)."""
import json, os
d = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "data", "estate_macro.json"), encoding="utf-8"))
print("rates", json.dumps(d["rates"], ensure_ascii=False))
for c in ("11680", "11440", "41135", "50110", "50130"):
    print(c, json.dumps(d["summary"][c], ensure_ascii=False))
for k, v in sorted(d["wide"].items()):
    print("wide", k, json.dumps(v, ensure_ascii=False))
ks = list(d["unsold"]); print("unsold", len(ks))
for k in ks[:45]: print("  ", k, d["unsold"][k][-1], d["unsold"][k][0], len(d["unsold"][k]))
m = d["map"]["mSale"]["11680"]; s = d["rone"]["mSale"][m]; print(m, s[:2], s[-2:])
m = d["map"]["wSale"]["11680"]; s = d["rone"]["wSale"][m]; print(m, s[:2], s[-3:])
