import os, json, io, zipfile, re, requests
from common import get
K = os.environ.get("DART_KEY", "")
j = get("https://m.stock.naver.com/api/stock/000660/integration", as_json=True)
print("KEYS", list(j.keys()))
for k, v in j.items():
    if "ndustry" in k or "ompar" in k or "consensus" in k.lower():
        print(k, json.dumps(v, ensure_ascii=False)[:1500])
lst = []
for d0, d1 in (("20261110", "20261203"),):
    for p in range(1, 14):
        jj = get("https://opendart.fss.or.kr/api/list.json", params={"crtfc_key": K, "bgn_de": d0, "end_de": d1, "pblntf_ty": "I", "page_count": 100, "page_no": p}, as_json=True)
        lst += jj.get("list", [])
        if p >= jj.get("total_page", 1): break
names = {}
for x in lst:
    n = x["report_nm"].strip()
    if any(w in n for w in ("공급계약", "시설투자", "유형자산", "투자")):
        names[n] = names.get(n, 0) + 1
print("NAMES", names)
def doc(rno):
    r = requests.get("https://opendart.fss.or.kr/api/document.xml", params={"crtfc_key": K, "rcept_no": rno}, timeout=30)
    z = zipfile.ZipFile(io.BytesIO(r.content)); t = z.read(z.namelist()[0]).decode("utf-8", "ignore")
    t = re.sub(r"<style.*?</style>", " ", t, flags=re.S); t = re.sub(r"<[^>]+>", " ", t); return re.sub(r"\s+", " ", t)
done = set()
for x in lst:
    n = x["report_nm"].strip().replace("[기재정정]", "")
    key = n
    if key in done or not any(w in n for w in ("공급계약체결", "신규시설투자", "유형자산취득")): continue
    done.add(key)
    print("DOC", x["corp_name"], n, doc(x["rcept_no"])[:1800])
