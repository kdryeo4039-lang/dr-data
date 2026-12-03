import os, json, io, zipfile, re
from common import get
K = os.environ.get("DART_KEY", "")
print("DART key len", len(K))
def show(name, url, **kw):
    try:
        t = get(url, **kw)
        print(f"===== {name} ({len(t)})\n", t[:1800])
    except Exception as e:
        print(f"===== {name} FAIL", e)
show("naver integration", "https://m.stock.naver.com/api/stock/000660/integration")
show("naver basic", "https://m.stock.naver.com/api/stock/000660/basic")
show("naver trend", "https://m.stock.naver.com/api/stock/000660/trend?pageSize=5")
show("naver frgn html", "https://finance.naver.com/item/frgn.naver?code=000660")
show("dart list", "https://opendart.fss.or.kr/api/list.json", params={"crtfc_key": K, "bgn_de": "20261125", "end_de": "20261203", "pblntf_ty": "I", "page_count": 100})
try:
    j = get("https://opendart.fss.or.kr/api/list.json", params={"crtfc_key": K, "bgn_de": "20261120", "end_de": "20261203", "pblntf_ty": "I", "page_count": 100}, as_json=True)
    sup = [x for x in j.get("list", []) if "공급계약" in x["report_nm"] or "시설투자" in x["report_nm"]]
    print("supply", len(sup), sup[:3])
    if sup:
        import requests
        r = requests.get("https://opendart.fss.or.kr/api/document.xml", params={"crtfc_key": K, "rcept_no": sup[0]["rcept_no"]}, timeout=30)
        z = zipfile.ZipFile(io.BytesIO(r.content))
        for n in z.namelist():
            t = z.read(n).decode("utf-8", "ignore")
            txt = re.sub(r"<[^>]+>", " ", t); txt = re.sub(r"\s+", " ", txt)
            print("DOC", n, txt[:2500])
except Exception as e:
    print("doc fail", e)
show("dart fin", "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json", params={"crtfc_key": K, "corp_code": "00164779", "bsns_year": "2026", "reprt_code": "11014"})
