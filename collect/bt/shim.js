// 백테스트용: 페이지의 fetch를 가로채, __BT.T 시점까지의 봉만 돌려준다 (미래 데이터 차단)
(function(){
  const P={'15m':900,'1h':3600,'4h':14400,'1d':86400};
  const ub=(B,x)=>{let lo=0,hi=B.length;while(lo<hi){const m=(lo+hi)>>1;if(B[m][0]<x)lo=m+1;else hi=m}return lo};
  function bars(iv,limit,to){
    const B=__BT.iv[iv]||[],T=__BT.T,p=P[iv];
    const n=ub(B,T-p+1);                       // t+p<=T 인 봉까지 = 마감된 봉
    let arr=B.slice(Math.max(0,n-limit-2),n);
    const t0=Math.floor(T/p)*p;let f;
    if(t0===T){const pv=arr[arr.length-1];if(pv)f=[T,pv[4],pv[4],pv[4],pv[4],0]}
    else{const H=__BT.iv['1h'],a=ub(H,t0),b=ub(H,T);const seg=H.slice(a,b);
      if(seg.length)f=[t0,seg[0][1],Math.max(...seg.map(x=>x[2])),Math.min(...seg.map(x=>x[3])),seg[seg.length-1][4],seg.reduce((s,x)=>s+x[5],0)]}
    if(f)arr.push(f);
    if(to&&to<t0){if(to<B[0][0])return[];const k=ub(B,to+1);arr=B.slice(Math.max(0,k-limit),Math.min(k,n))}   // 과거 페이지: 마감 봉 전체에서 자름 (Gemini 지적 반영)
    else if(to){const k=ub(arr,to+1);arr=arr.slice(0,k)}
    return arr.slice(-limit).map(x=>({t:x[0],o:String(x[1]),h:String(x[2]),l:String(x[3]),c:String(x[4]),v:x[5],sum:'0'}));
  }
  const J=o=>Promise.resolve(new Response(JSON.stringify(o),{status:200,headers:{'Content-Type':'application/json'}}));
  window.fetch=function(u){u=String(u);
    if(!window.__BT)return J([]);
    if(u.includes('/candlesticks')){const q=new URL(u).searchParams;return J(bars(q.get('interval'),+(q.get('limit')||100),q.get('to')?+q.get('to'):0))}
    if(/futures\/usdt\/contracts\/[A-Z0-9_]+/.test(u))return J(__BT.info);
    if(/futures\/usdt\/contracts(\?|$)/.test(u))return J([{name:__BT.info.name,contract_type:__BT.info.contract_type||'',in_delisting:false}]);
    return J([]);
  };
})();
