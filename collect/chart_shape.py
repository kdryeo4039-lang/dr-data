"""차트 모양 읽기 (연구에서 옮김): 주봉 오름 다리 수·가파름, 다리 안 작은 다리 수, 쌍봉@볼린저 상단 이탈."""

import numpy as np, pandas as pd
def wk(d): return d.resample('W-FRI').agg({'Open':'first','High':'max','Low':'min','Close':'last'}).dropna()
def zz(H,L,th):
    piv=[];mode=None;ei=0;ep=None
    for i in range(len(H)):
        if mode is None:
            if H[i]/L[:i+1].min()-1>th: j=int(np.argmin(L[:i+1])); piv.append((j,'L',L[j])); mode='up'; ei,ep=i,H[i]
            elif 1-L[i]/H[:i+1].max()>th: j=int(np.argmax(H[:i+1])); piv.append((j,'H',H[j])); mode='dn'; ei,ep=i,L[i]
            continue
        if mode=='up':
            if H[i]>=ep: ei,ep=i,H[i]
            elif 1-L[i]/ep>th: piv.append((ei,'H',ep)); mode='dn'; ei,ep=i,L[i]
        else:
            if L[i]<=ep: ei,ep=i,L[i]
            elif H[i]/ep-1>th: piv.append((ei,'L',ep)); mode='up'; ei,ep=i,H[i]
    if mode: piv.append((ei,'H' if mode=='up' else 'L',ep))
    return piv
def legs(d_daily, lookback=104):
    w=wk(d_daily).iloc[-lookback:]
    if len(w)<30: return None
    H,L,C=w.High.values,w.Low.values,w.Close.values
    th=max(0.06,2.5*np.median((H-L)/C))
    b=int(np.argmin(L)); H2,L2=H[b:],L[b:]
    P=zz(H2,L2,th)
    if not P: return dict(leg=0,th=th)
    # 오름 다리: L→H 쌍. 저점을 못 올린(앞 저점 깬) 경우 다시 1부터
    ups=[];lows=[];last_low=None
    for k in range(len(P)-1):
        p,q=P[k],P[k+1]
        if p[1]=='L':
            if last_low is not None and p[2]<last_low: ups=[]
            last_low=p[2]
            if q[1]=='H': ups.append(((q[2]/p[2]-1)/max(1,q[0]-p[0]),p,q))
    cur=P[-1]; in_up=cur[1]=='H'
    leg=len(ups); last=C[-1]
    hi=max(H2); near=last>=hi*0.95
    steep=ups[-1][0]/np.mean([u[0] for u in ups[:-1]]) if len(ups)>=2 else 1.0
    gain=(hi/L2.min()-1)
    return dict(leg=leg,in_up=in_up,near_high=bool(near),steep=round(float(steep),2),from_base=round(float(gain),2),th=round(th,3),
                pull=round(float(last/hi-1),3))

def sublegs(d):
    """주봉 큰 다리 시작(최근 큰 저점) 이후 일봉 작은 오름 다리 수 (저점 올림 유지)"""
    w=d.iloc[-260:]; H,L,C=w.High.values,w.Low.values,w.Close.values
    th=max(0.04,2.5*np.median((H-L)/C))
    # 큰 다리 시작 = 최근 주봉 지그재그 마지막 저점 근사: 고점에서 거꾸로 가며 −(주봉 기준폭) 이상 눌린 마지막 저점
    wk=d.resample('W-FRI').agg({'High':'max','Low':'min','Close':'last'}).dropna().iloc[-104:]
    wth=max(0.06,2.5*np.median((wk.High-wk.Low)/wk.Close))
    P=zz(wk.High.values,wk.Low.values,wth); lows=[p for p in P if p[1]=='L']
    if not lows: return 0
    start=wk.index[lows[-1][0]]-pd.Timedelta(days=6)
    s=d[d.index>=start]
    if len(s)<10: return 0
    Q=zz(s.High.values,s.Low.values,th); n=0; last=None
    for k in range(len(Q)-1):
        p,q=Q[k],Q[k+1]
        if p[1]=='L':
            if last is not None and p[2]<last: n=0
            last=p[2]
            if q[1]=='H': n+=1
    return n
def dtop_bb(d):
    w=d.iloc[-60:]; C=w.Close; m=C.rolling(20).mean(); sd=C.rolling(20).std(); bbp=((C-m)/(2*sd)).values
    H,L=w.High.values,w.Low.values; a=np.mean(H[-14:]-L[-14:])
    piv=[i for i in range(len(w)-40,len(w)-2) if i>=2 and H[i]>=H[max(0,i-5):i+6].max()]
    if len(piv)<2: return False
    i1,i2=piv[-2],piv[-1]
    if i2-i1<3: return False
    return bool(abs(H[i2]/H[i1]-1)<0.03 and bbp[i2]>=0.8 and C.values[-1]<min(H[i1],H[i2])-a)
