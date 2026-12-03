import os, requests
K = os.environ.get("DATA_GO_KR_KEY", "").strip()
print("raw len", len(os.environ.get("DATA_GO_KR_KEY", "")), "stripped", len(K), "hex?", all(c in "0123456789abcdef" for c in K))
print("key len", len(K))
def show(n, url, params):
    try:
        r = requests.get(url, params=params, timeout=30)
        print(f"===== {n} HTTP {r.status_code} len {len(r.text)}\n{r.text[:1500]}\n")
    except Exception as e:
        print("=====", n, "FAIL", e)
show("trade", "https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade", {"serviceKey": K, "LAWD_CD": "11680", "DEAL_YMD": "202611", "numOfRows": 3, "pageNo": 1})
show("rent", "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent", {"serviceKey": K, "LAWD_CD": "11680", "DEAL_YMD": "202611", "numOfRows": 3, "pageNo": 1})
B = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/"
for ep in ("getAPTLttotPblancDetail", "getAPTLttotPblancMdl", "getRemndrLttotPblancDetail", "getRemndrLttotPblancMdl"):
    show(ep, B + ep, {"page": 1, "perPage": 2, "serviceKey": K, "returnType": "JSON"})
