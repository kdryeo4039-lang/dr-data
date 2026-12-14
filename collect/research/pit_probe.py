"""그때의 주도주용 자료원 확인: 상장폐지 목록(KIND), 폐지 종목 일봉(네이버 fchart / FDR)."""
import requests, re, traceback
H={"User-Agent":"Mozilla/5.0"}
def t(name,f):
    try:print(name,'→',f(),flush=True)
    except Exception as e:print(name,'실패',repr(e)[:200],flush=True)
def fchart(code):
    r=requests.get("https://fchart.stock.naver.com/sise.nhn",params={"symbol":code,"timeframe":"day","count":6000,"requestType":0},headers=H,timeout=30)
    items=re.findall(r'data="([^"]+)"',r.text);return len(items),items[:1],items[-1:]
for c in ("117930","067250","005930","035720"):t(f"네이버 fchart {c}",lambda c=c:fchart(c))
def fdr_del():
    import FinanceDataReader as fdr;d=fdr.StockListing('KRX-DELISTING');return len(d),list(d.columns)[:10],d.head(3).to_dict('records')
t("FDR 상장폐지 목록",fdr_del)
def fdr_px():
    import FinanceDataReader as fdr;d=fdr.DataReader('117930','2015-01-01','2017-12-31');return len(d),str(d.tail(2))
t("FDR 한진해운 일봉",fdr_px)
def kind():
    r=requests.post("https://kind.krx.co.kr/investwarn/delcompany.do",data={"method":"searchDelCompanySub","currentPageSize":"3000","pageIndex":"1","orderMode":"1","orderStat":"D","searchMode":"","forward":"delcompany_down","fromDate":"2000-01-01","toDate":"2026-12-14"},headers=H,timeout=60)
    return r.status_code,len(r.text),r.text[:300].replace('\n',' ')
t("KIND 상장폐지현황",kind)
