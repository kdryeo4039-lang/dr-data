"""R-ONE·ECOS 키 확인 + 표 목록 찾기 (키 값은 절대 출력 안 함)."""
import os, json, urllib.request, urllib.parse
R=os.environ.get('RONE_KEY',''); E=os.environ.get('ECOS_KEY','')
print('RONE_KEY 있음:',bool(R),'길이',len(R),'| ECOS_KEY 있음:',bool(E),'길이',len(E))
def get(u):
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=40) as r:return r.read().decode('utf-8','replace')
    except Exception as e:return 'ERR '+repr(e)[:200]
hide=lambda s:s.replace(R,'***').replace(E,'***') if (R or E) else s
if E:
    for code,item,cyc,nm in [('722Y001','0101000','M','기준금리'),('121Y006','BECBLA0302','M','주담대 금리(신규)')]:
        t=get(f'https://ecos.bok.or.kr/api/StatisticSearch/{E}/json/kr/1/5/{code}/{cyc}/202501/202612/{item}')
        print('ECOS',nm,hide(t)[:400])
    t=get(f'https://ecos.bok.or.kr/api/StatisticTableList/{E}/json/kr/1/2000')
    try:
        rows=json.loads(t)['StatisticTableList']['row']
        for r in rows:
            n=r.get('STAT_NAME','')
            if any(k in n for k in ('주택','가계대출','기준금리','대출금리','주택담보')):print('  ECOS 표',r.get('STAT_CODE'),n,r.get('CYCLE'))
    except Exception as e:print('ECOS 목록 실패',hide(t)[:300])
if R:
    for u in [f'https://www.reb.or.kr/r-one/openapi/SttsApiTbl.do?KEY={R}&Type=json&pIndex=1&pSize=1000']:
        t=get(u);print('R-ONE 목록',hide(t)[:300])
        try:
            j=json.loads(t);rows=j['SttsApiTbl'][1]['row']
            for r in rows:
                n=r.get('STATBL_NM','')
                if any(k in n for k in ('아파트','매매가격지수','전세가격지수','주간')):print('  R-ONE 표',r.get('STATBL_ID'),n,r.get('DTACYCLE_CD',''))
        except Exception as e:print('R-ONE 목록 해석 실패',repr(e)[:100])
