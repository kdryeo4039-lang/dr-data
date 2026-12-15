"""부동산: 아파트 매매·전월세 실거래가(국토부) 지역별 집계 + 청약홈 분양 공고.

출력
  data/estate.json          지역 목록·월별 집계(매매 중위가, 전세 중위가, 전세가율, 월세비중, 갱신요구권, 갭)
  data/re/{code}.json       지역별 최근 3개월 매매 거래 목록
  data/subscribe.json       청약 공고 (일반·무순위), 주택형별 분양 최고가
  data/state/re_cache.json  지역·월별 집계 캐시 (지난 달은 다시 안 받음)
"""
import os, re, json, time, statistics as st, traceback, datetime as dt
import requests
from common import save, load, DATA, KST

K = os.environ.get("DATA_GO_KR_KEY", "").strip()
NOW = dt.datetime.now(KST)

REGIONS = [
    ("서울", "종로구", "11110"), ("서울", "중구", "11140"), ("서울", "용산구", "11170"), ("서울", "성동구", "11200"), ("서울", "광진구", "11215"),
    ("서울", "동대문구", "11230"), ("서울", "중랑구", "11260"), ("서울", "성북구", "11290"), ("서울", "강북구", "11305"), ("서울", "도봉구", "11320"),
    ("서울", "노원구", "11350"), ("서울", "은평구", "11380"), ("서울", "서대문구", "11410"), ("서울", "마포구", "11440"), ("서울", "양천구", "11470"),
    ("서울", "강서구", "11500"), ("서울", "구로구", "11530"), ("서울", "금천구", "11545"), ("서울", "영등포구", "11560"), ("서울", "동작구", "11590"),
    ("서울", "관악구", "11620"), ("서울", "서초구", "11650"), ("서울", "강남구", "11680"), ("서울", "송파구", "11710"), ("서울", "강동구", "11740"),
    ("경기", "성남 분당구", "41135"), ("경기", "과천시", "41290"), ("경기", "하남시", "41450"), ("경기", "광명시", "41210"), ("경기", "용인 수지구", "41465"),
    ("경기", "수원 영통구", "41117"), ("경기", "고양 일산동구", "41285"), ("경기", "화성시", "41590"),
    ("인천", "연수구", "28185"), ("인천", "부평구", "28237"),
    ("광역시", "부산 해운대구", "26350"), ("광역시", "부산 수영구", "26500"), ("광역시", "대구 수성구", "27260"), ("광역시", "대전 유성구", "30200"),
    ("광역시", "광주 남구", "29155"), ("광역시", "울산 남구", "31140"), ("세종", "세종시", "36110"),
    ("제주", "제주시", "50110"), ("제주", "서귀포시", "50130"),
]



def load_cache():
    """캐시: 15년치라 100MB를 넘어 GitHub에 못 올라감(12/7 밤 수집 전부 실패) → gzip으로 저장. 예전 .json도 읽음."""
    import gzip
    pz = os.path.join(DATA, "state", "re_cache.json.gz")
    try:
        with gzip.open(pz, "rt", encoding="utf-8") as f:
            return json.load(f).get("c", {})
    except Exception:
        return (load("state/re_cache.json", {}) or {}).get("c", {})

def save_cache(cache):
    import gzip
    pz = os.path.join(DATA, "state", "re_cache.json.gz"); os.makedirs(os.path.dirname(pz), exist_ok=True)
    with gzip.open(pz, "wt", encoding="utf-8", compresslevel=9) as f:
        json.dump({"c": cache}, f, ensure_ascii=False, separators=(",", ":"))
    old = os.path.join(DATA, "state", "re_cache.json")
    if os.path.exists(old): os.remove(old)
    print("saved", pz, os.path.getsize(pz), "bytes")


def months(n):
    out, y, m = [], NOW.year, NOW.month
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def tag(it, n):
    m = re.search(rf"<{n}>([^<]*)</{n}>", it)
    return m.group(1).strip() if m else ""


def fetch(svc, code, ym):
    rows, page, total = [], 1, 1
    while len(rows) < total and page <= 15:
        for i in range(3):
            try:
                r = requests.get(f"https://apis.data.go.kr/1613000/{svc}/get{svc}", params={"serviceKey": K, "LAWD_CD": code, "DEAL_YMD": ym, "numOfRows": 1000, "pageNo": page}, timeout=40)
                t = r.text
                if "<resultCode>000</resultCode>" not in t:
                    raise RuntimeError(t[:200])
                break
            except Exception as e:  # noqa: BLE001
                if i == 2:
                    raise
                time.sleep(2 + i * 3)
        total = int(tag(t, "totalCount") or 0)
        items = re.findall(r"<item>(.*?)</item>", t, re.S)
        if not items:
            break
        rows += items
        page += 1
    return rows


def n(s):
    s = str(s or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def med(a):
    a = [x for x in a if x is not None]
    return round(st.median(a)) if a else None


def agg_month(code, ym):
    sale_raw = fetch("RTMSDataSvcAptTrade", code, ym)
    rent_raw = fetch("RTMSDataSvcAptRent", code, ym) if ym >= "201101" else []   # 전월세 실거래는 2011-01부터 → 그 전은 안 부름(호출 절약)
    sales, deals, cxs = [], [], {}
    for it in sale_raw:
        if tag(it, "cdealType") in ("O", "Y"):
            continue
        a, ar = n(tag(it, "dealAmount")), n(tag(it, "excluUseAr"))
        if not a or not ar:
            continue
        sales.append((a, ar))
        cxs.setdefault(f"{tag(it, 'aptNm')}|{tag(it, 'umdNm')}|{round(ar)}", []).append(a / ar)
        deals.append({"apt": tag(it, "aptNm"), "dong": tag(it, "umdNm"), "amt": a, "ar": ar, "fl": tag(it, "floor"), "by": tag(it, "buildYear"),
                      "d": f"{tag(it, 'dealYear')}-{int(tag(it, 'dealMonth') or 0):02d}-{int(tag(it, 'dealDay') or 0):02d}"})
    jeon, wol, rr, rr_n = [], 0, 0, 0
    jk, wk = {}, {}   # 같은 단지·같은 면적별 전세 보증금 / 월세 (보증금, 월세)
    for it in rent_raw:
        dep, mr, ar = n(tag(it, "deposit")), n(tag(it, "monthlyRent")), n(tag(it, "excluUseAr"))
        if not dep or not ar:
            continue
        key = f"{tag(it, 'aptNm')}|{tag(it, 'umdNm')}|{round(ar)}"
        if (mr or 0) > 0:
            wol += 1
            wk.setdefault(key, []).append((dep, mr))
        else:
            jeon.append((dep, ar))
            jk.setdefault(key, []).append((dep, ar))
        u = tag(it, "useRRRight")
        if u:
            rr_n += 1
            rr += 1 if "사용" in u else 0
    # 전월세 전환율: 같은 단지·같은 면적에 전세와 월세가 둘 다 있을 때, 월세×12 ÷ (전세 보증금 − 월세 보증금)
    cvr = []
    for k, ws in wk.items():
        if k in jk:
            J, D, M = st.median([d for d, _ in jk[k]]), st.median([d for d, _ in ws]), st.median([m for _, m in ws])
            if J - D > 0.2 * J:
                r = M * 12 / (J - D) * 100
                if 1 <= r <= 20:
                    cvr.append(round(r, 2))
    band = lambda xs: [a for a, ar in xs if 60 < ar <= 85]  # noqa: E731
    s85, j85 = med(band(sales)), med(band(jeon))
    rentN = len(jeon) + wol
    return {"n": len(sales), "med": med([a for a, _ in sales]), "pp": med([a / ar * 3.3058 for a, ar in sales]), "m85": s85,
            "jn": len(jeon), "jmed": med([d for d, _ in jeon]), "j85": j85,
            "jr": round(j85 / s85 * 100, 1) if s85 and j85 else None,
            "gap": round(s85 - j85) if s85 and j85 else None,
            "wolShare": round(wol / rentN * 100, 1) if rentN else None,
            "rrShare": round(rr / rentN * 100, 1) if rentN and rr_n else None,
            "cx": {k: [round(st.median(v), 1), len(v)] for k, v in cxs.items()},
            "jcx": {k: [round(st.median([d / a for d, a in v]), 1), len(v)] for k, v in jk.items()},
            "cvr": cvr[:120], "v": 2}, deals



class CX:
    """같은 단지·같은 면적(1㎡ 단위) 끼리만 비교한 가격 변화율 도구. field='cx' 매매, 'jcx' 전세.
    win(e): 끝 달 인덱스 e부터 3개월(ms는 최신순, e=1이 지난달)의 단지별 ㎡당 가격.
    chg(a, b): 겹치는 단지들의 가격 비율 중앙값 − 1 (%)."""
    def __init__(self, code, ms, cache, field="cx", min_pairs=5):
        self.code, self.ms, self.cache, self.f, self.mp, self.memo = code, ms, cache, field, min_pairs, {}

    def win(self, e):
        if e in self.memo:
            return self.memo[e]
        acc = {}
        for i in (e, e + 1, e + 2):
            c = self.cache.get(f"{self.code}-{self.ms[i]}") if i < len(self.ms) else None
            if not c or self.f not in c:
                self.memo[e] = None
                return None
            for k, (v, nn) in c[self.f].items():
                acc.setdefault(k, []).extend([v] * min(nn, 3))
        self.memo[e] = {k: st.median(v) for k, v in acc.items()}
        return self.memo[e]

    def chg(self, e_new, e_old):
        a, b = self.win(e_new), self.win(e_old)
        if a is None or b is None:
            return None
        r = [a[k] / b[k] for k in a.keys() & b.keys() if b[k]]
        return {"chg": round((st.median(r) - 1) * 100, 1), "n": len(r)} if len(r) >= self.mp else None

    def q(self, e):   # 끝 달 e의 3개월 vs 그 앞 3개월
        return self.chg(e, e + 3)


def vol(code, ms, cache, e):   # 거래량: 끝 달 e의 3개월 건수 ÷ 그 앞 3개월 건수
    g = lambda i: (cache.get(f"{code}-{ms[i]}") or {}).get("n") if i < len(ms) else None  # noqa: E731
    a, b = [g(i) for i in (e, e + 1, e + 2)], [g(i) for i in (e + 3, e + 4, e + 5)]
    if None in a or None in b or not sum(b):
        return None
    return sum(a) / sum(b)


QB = [(-99, -1.0, "내림"), (-1.0, -0.3, "약하게 내림"), (-0.3, 0.3, "보합"), (0.3, 1.0, "약하게 오름"), (1.0, 99, "오름")]
VB = [(0, 0.87, "거래 줄어듦"), (0.87, 1.15, "거래 비슷"), (1.15, 99, "거래 늘어남")]
qb = lambda x: next(nm for lo, hi, nm in QB if lo < x <= hi) if x is not None else None  # noqa: E731
vb = lambda x: next(nm for lo, hi, nm in VB if lo < x <= hi) if x is not None else None  # noqa: E731


HZ = (12, 36, 60)


def base_rates(tools, ms, cache):
    """과거 기록: 같은 단지 가격 흐름(3개월 vs 그 앞 3개월)과 거래량 흐름이 비슷했을 때, 6개월 뒤 같은 단지 가격이 어땠나.
    모든 지역·모든 달을 모음. 이웃한 달끼리 겹쳐서 실제로 독립된 사례 수는 n보다 훨씬 적음."""
    obs = []
    for code, t in tools.items():
        for e in range(7, len(ms) - 5):
            q, f = t.q(e), t.chg(e - 6, e)
            if q and f:
                o = {"code": code, "ym": ms[e], "q": q["chg"], "v": vol(code, ms, cache, e), "f": f["chg"]}
                for h in HZ:   # 1·3·5년 뒤 같은 단지 가격 변화
                    if e - h >= 1:
                        g = t.chg(e - h, e)
                        if g:
                            o[f"f{h}"] = g["chg"]
                obs.append(o)
    return obs


def summarize(rows):
    if not rows:
        return None
    f = sorted(r["f"] for r in rows)
    pct = lambda p: f[min(len(f) - 1, int(p * len(f)))]  # noqa: E731
    ups = [x for x in f if x > 0]
    dns = [x for x in f if x < 0]
    upAvg = round(st.mean(ups), 1) if ups else None   # 오를 때 평균 폭
    dnAvg = round(st.mean(dns), 1) if dns else None   # 내릴 때 평균 폭
    return {"n": len(f), "up": round(len(ups) / len(f) * 100), "dn": round(len(dns) / len(f) * 100),
            "med": round(st.median(f), 1), "p25": pct(0.25), "p75": pct(0.75),
            "upAvg": upAvg, "dnAvg": dnAvg, "ev": round(st.mean(f), 2),          # 기대값 = 전체 평균 변화
            "pay": round(upAvg / -dnAvg, 2) if (upAvg and dnAvg) else None,      # 손익비 = 오를 때 평균 ÷ 내릴 때 평균
            "p10": pct(0.10), "p90": pct(0.90)}


def check_fc(obs):
    """확률 칸 검증: 앞 기간 사례로 만든 확률을 뒤 기간 사례에 맞춰 봄. 앞 기간의 6개월 뒤 결과가 뒤 기간에 겹치지 않게 6개월 띄움."""
    if len(obs) < 200:
        return None
    mi = lambda ym: int(ym[:4]) * 12 + int(ym[4:]) - 1  # noqa: E731
    yms = sorted({o["ym"] for o in obs})
    cut = yms[int(len(yms) * 0.6)]
    train = [o for o in obs if mi(o["ym"]) <= mi(cut) - 6]
    test = [o for o in obs if o["ym"] >= cut]
    if len(train) < 100 or len(test) < 50:
        return None
    p0 = sum(o["f"] > 0 for o in train) / len(train)
    pb = {}
    for o in train:
        pb.setdefault(qb(o["q"]), []).append(o["f"] > 0)
    hit = bhit = br = bbr = 0
    for o in test:
        g = pb.get(qb(o["q"]), [])
        p = sum(g) / len(g) if len(g) >= 20 else p0
        y = o["f"] > 0
        hit += (p >= 0.5) == y
        bhit += (p0 >= 0.5) == y
        br += (p - y) ** 2
        bbr += (p0 - y) ** 2
    n = len(test)
    return {"train": len(train), "test": n, "cut": cut, "hit": round(hit / n * 100, 1), "baseHit": round(bhit / n * 100, 1),
            "brier": round(br / n, 3), "baseBrier": round(bbr / n, 3), "testUp": round(sum(o["f"] > 0 for o in test) / n * 100, 1)}


def outlook(code, q_now, v_now, obs):
    if q_now is None:
        return None
    b_q, b_v = qb(q_now), vb(v_now)
    same = [o for o in obs if qb(o["q"]) == b_q and (b_v is None or vb(o["v"]) == b_v)]
    used = "흐름+거래량"
    if len(same) < 40:
        same, used = [o for o in obs if qb(o["q"]) == b_q], "흐름만"
    local = [o for o in obs if o["code"] == code and qb(o["q"]) == b_q]
    hz = {}
    for h in HZ:
        k = f"f{h}"
        sh = [{"f": o[k]} for o in obs if qb(o["q"]) == b_q and k in o]
        bh = [{"f": o[k]} for o in obs if k in o]
        hz[str(h)] = {"all": summarize(sh), "base": summarize(bh),
                      "from": min((o["ym"] for o in obs if k in o), default=None), "to": max((o["ym"] for o in obs if k in o), default=None)}
    return {"qb": b_q, "vb": b_v, "used": used, "all": summarize(same), "base": summarize(obs), "hz": hz,
            "local": summarize(local) if len(local) >= 8 else None, "localN": len(local),
            "from": min(o["ym"] for o in obs) if obs else None, "to": max(o["ym"] for o in obs) if obs else None}



# ---- 3년 보고 고르기 (12/8 시험, re_test: 44곳 2014~2023 시작점, 같은 단지 3년 뒤 가격) ----
# 같은 달 안 지역 순위로 위 1/3 − 아래 1/3, 3년 뒤 같은 단지 가격 차이 (앞 2014~18 / 뒤 2019~23 시작, 두 구간 모두 같은 방향인 것만 씀):
#   지난 3년 많이 오른 곳  −3.6%p / −9.7%p   → 이미 많이 오른 곳은 3년 뒤 덜 오름
#   거래량 늘어난 곳       +5.8%p / +4.6%p   → 거래가 붙는 곳이 3년 뒤 더 오름
#   (전세가율·1년 변화·월세 비중은 두 구간 방향이 다르거나 작아서 안 씀)
# 전국 시점: 지난 3년 전국 평균 상승과 다음 3년은 상관 −0.68 — 단 독립된 3년 구간이 2~3개뿐이라 참고만.
LONG_CHECK = {"c36p": [-3.6, -9.7], "vol": [5.8, 4.6], "natCorr": -0.68, "period": "2014~2023 시작, 44곳"}

def ym_add(ym, k):
    y, m = int(ym[:4]), int(ym[4:]); t = y * 12 + m - 1 + k
    return f"{t // 12}{t % 12 + 1:02d}"

def cx_px(cache, code, ym):
    d = {}
    for k in range(3):
        for key, (p, n_) in ((cache.get(f"{code}-{ym_add(ym, -k)}") or {}).get("cx") or {}).items():
            d.setdefault(key, []).extend([p] * max(1, n_))
    return {k: sum(v) / len(v) for k, v in d.items()}

def cx_change(cache, code, a, b, minn=5):
    A, B = cx_px(cache, code, a), cx_px(cache, code, b); ks = [k for k in A if k in B]
    if len(ks) < minn: return None
    r = sorted(B[k] / A[k] - 1 for k in ks); return r[len(r) // 2]

def long_view(cache, ms):
    """지역마다 지난 3년 같은 단지 변화·거래량 추세(3개월÷12개월) → 44곳 중 순위. 전국 지난 3년 평균의 과거 분포 안 위치."""
    e = ms[1]   # 다 찬 마지막 달
    rows = {}
    for _, _, code in REGIONS:
        c36 = cx_change(cache, code, ym_add(e, -36), e)
        nn = [(cache.get(f"{code}-{ym_add(e, -k)}") or {}).get("n") or 0 for k in range(12)]
        v = (sum(nn[:3]) / 3) / (sum(nn) / 12) if sum(nn) else None
        rows[code] = {"c36p": round(c36 * 100, 1) if c36 is not None else None, "vol12": round(v, 2) if v else None}
    def rank(key):
        xs = sorted(r[key] for r in rows.values() if r[key] is not None)
        for r in rows.values():
            r[key + "R"] = round(sum(1 for x in xs if x < r[key]) / max(1, len(xs) - 1), 2) if r[key] is not None else None
    rank("c36p"); rank("vol12")
    for r in rows.values():
        a, b = r.get("c36pR"), r.get("vol12R"); sc = 0
        if a is not None: sc += 1 if a <= 1 / 3 else -1 if a >= 2 / 3 else 0
        if b is not None: sc += 1 if b >= 2 / 3 else -1 if b <= 1 / 3 else 0
        r["score"] = sc
        r["verdict"] = "확인 못 함 · " + ("3년 보고 유리한 쪽" if sc >= 1 else "3년 보고 불리한 쪽" if sc <= -1 else "중간")   # PREREG A(12/15): 지난 3년 상승은 서울 25구 안에서 방향이 뒤집혀 실패
    # 전국: 달마다 44곳 평균 지난 3년 변화 — 지금이 과거 중 어디쯤
    hist = []
    for i in range(1, len(ms) - 40, 3):
        vals = [cx_change(cache, code, ym_add(ms[i], -36), ms[i]) for _, _, code in REGIONS]
        vals = [x for x in vals if x is not None]
        if len(vals) >= 20: hist.append((ms[i], sum(vals) / len(vals)))
    nat = None
    if hist:
        now = hist[0][1]; past = [h for _, h in hist[1:]]
        nat = {"c36p": round(now * 100, 1), "pct": round(sum(1 for x in past if x < now) / max(1, len(past)), 2), "n": len(past),
               "from": hist[-1][0], "hi": round(max(past) * 100, 1) if past else None, "lo": round(min(past) * 100, 1) if past else None}
    return rows, nat

def regions():
    from concurrent.futures import ThreadPoolExecutor
    cache = load_cache()
    ms = months(252)  # 2006-01~ (동령 12/16 승인, PREREG E): 2008~10 하락기를 표본에 넣으려고 넓힘. 예전 184(2011-09~). 최신 달부터 채우고 나머지는 실행마다 이어 받음
    fresh = set(ms[:2])  # 이번 달·지난 달은 신고가 계속 들어와서 매번 새로
    t0 = time.time()
    todo = [(code, ym) for ym in ms for _, _, code in REGIONS if ym in fresh or (cache.get(f"{code}-{ym}") or {}).get("v") != 2]   # 최신 달부터
    todo = todo[:1300]   # 한 번에 너무 많이 받지 않게 (API 하루 한도) — 나머지는 다음 실행에서 이어서
    print("받을 지역·월", len(todo))
    deals_by = {}

    def job(cy):
        code, ym = cy
        if time.time() - t0 > 22 * 60:  # 시간 예산 — 남은 건 다음 실행에서
            return cy, None, None
        try:
            a, deals = agg_month(code, ym)
            return cy, a, deals
        except Exception as e:  # noqa: BLE001
            print("fail", code, ym, str(e)[:120])
            return cy, None, None
    with ThreadPoolExecutor(6) as ex:
        for (code, ym), a, deals in ex.map(job, todo):
            if a is not None:
                cache[f"{code}-{ym}"] = a
                if ym in ms[:3]:
                    deals_by.setdefault(code, []).extend(deals)
    print("받은 시간", round(time.time() - t0), "초")
    out = []
    os.makedirs(os.path.join(DATA, "re"), exist_ok=True)
    tools = {code: CX(code, ms, cache) for _, _, code in REGIONS}
    obs = base_rates(tools, ms, cache)
    print("과거 사례", len(obs))
    try: LV, NAT = long_view(cache, ms)
    except Exception as e: print("long_view 실패", e); LV, NAT = {}, None
    for grp, name, code in REGIONS:
        T, TJ = tools[code], CX(code, ms, cache, "jcx")
        cxq = [{"ym": ms[e], **x} for e in range(24, 0, -1) for x in [T.q(e)] if x]
        jxq = [{"ym": ms[e], **x} for e in range(24, 0, -1) for x in [TJ.q(e)] if x]
        sy, jq, jy = T.chg(1, 13), TJ.q(1), TJ.chg(1, 13)
        cv = [r for i in (1, 2, 3) for r in (cache.get(f"{code}-{ms[i]}") or {}).get("cvr", [])]
        v_now = vol(code, ms, cache, 1)
        series, recent = [], []
        for ym in reversed(ms[:13]):
            key = f"{code}-{ym}"
            if key in cache:
                series.append({"ym": ym, **{k: v for k, v in cache[key].items() if k != "cx"}})
        recent = deals_by.get(code, [])
        if recent:
            recent.sort(key=lambda d: d["d"], reverse=True)
            with open(os.path.join(DATA, "re", code + ".json"), "w", encoding="utf-8") as f:
                json.dump({"code": code, "deals": recent[:600]}, f, ensure_ascii=False, separators=(",", ":"))

        def m3(k, i0, i1):
            v = [x.get(k) for x in series[i0:i1] if x.get(k)]
            return st.median(v) if v else None
        last3s, prev3s = m3("m85", -3, None), m3("m85", -6, -3)
        last3j, prev3j = m3("j85", -3, None), m3("j85", -6, -3)
        y1s = m3("m85", 0, 3)
        peak = max([m3("m85", i, i + 3) or 0 for i in range(0, max(1, len(series) - 2))] or [0])
        jr_now = round(last3j / last3s * 100, 1) if last3s and last3j else None
        jr_y = (lambda a, b: round(b / a * 100, 1) if a and b else None)(m3("m85", 0, 3), m3("j85", 0, 3))
        out.append({"grp": grp, "name": name, "code": code, "series": series,
                    "now": {"s85": last3s, "j85": last3j, "jr": jr_now, "jrChg": round(jr_now - jr_y, 1) if jr_now and jr_y else None,
                            "s6": round((last3s / prev3s - 1) * 100, 1) if last3s and prev3s else None,
                            "j6": round((last3j / prev3j - 1) * 100, 1) if last3j and prev3j else None,
                            "s1y": round((last3s / y1s - 1) * 100, 1) if last3s and y1s else None,
                            "peak": round((last3s / peak - 1) * 100, 1) if last3s and peak else None,
                            "gap": round(last3s - last3j) if last3s and last3j else None,
                            "n3": sum(x.get("n") or 0 for x in series[-4:-1]),
                            "wol": series[-2].get("wolShare") if len(series) > 1 else None, "rr": series[-2].get("rrShare") if len(series) > 1 else None,
                            "cxQ": T.q(1)["chg"] if T.q(1) else None, "cxQn": T.q(1)["n"] if T.q(1) else None,
                            "cxY": sy["chg"] if sy else None, "cxYn": sy["n"] if sy else None,
                            "jxQ": jq["chg"] if jq else None, "jxQn": jq["n"] if jq else None,
                            "jxY": jy["chg"] if jy else None, "jxYn": jy["n"] if jy else None,
                            "vol": round(v_now, 2) if v_now else None,
                            "cv": round(st.median(cv), 2) if len(cv) >= 5 else None, "cvN": len(cv),
                            "fc": outlook(code, T.q(1)["chg"] if T.q(1) else None, v_now, obs),
                            "long": LV.get(code)},
                    "cxSeries": cxq, "jxSeries": jxq})
        print("ok", name, len(series))
    save_cache(cache)
    have = sum(1 for k, v in cache.items() if v.get("v") == 2)
    save("estate.json", {"regions": out, "obsN": len(obs), "fill": {"have": have, "need": len(REGIONS) * len(ms)}, "fcCheck": check_fc(obs), "longCheck": LONG_CHECK, "longNat": NAT,
                         "note": "전용 60~85㎡ 기준 3개월 중위가(참고용). cxQ/cxY = 같은 단지·같은 면적끼리 비교한 매매 3개월/1년 변화율, jxQ/jxY = 전세. "
                                 "cv = 전월세 전환율(같은 단지 전세·월세 짝, 최근 3개월). fc = 과거 비슷한 흐름 뒤 6개월 같은 단지 가격 변화(모든 지역·달 모음)"})


def subscribe():
    B = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/"
    since = (NOW - dt.timedelta(days=20)).strftime("%Y-%m-%d")

    def get(ep, **cond):
        p = {"page": 1, "perPage": 300, "serviceKey": K, "returnType": "JSON"}
        p.update(cond)
        r = requests.get(B + ep, params=p, timeout=40)
        r.raise_for_status()
        return r.json().get("data", [])
    rows = []
    for kind, dep, mep in (("일반", "getAPTLttotPblancDetail", "getAPTLttotPblancMdl"), ("무순위", "getRemndrLttotPblancDetail", "getRemndrLttotPblancMdl")):
        det = get(dep, **{"cond[RCRIT_PBLANC_DE::GTE]": since})
        for d in det:
            hm = d.get("HOUSE_MANAGE_NO")
            try:
                mdl = get(mep, **{"cond[HOUSE_MANAGE_NO::EQ]": hm})
            except Exception:  # noqa: BLE001
                mdl = []
            types = [{"ty": m.get("HOUSE_TY"), "ar": n(re.sub(r"[A-Z]+$", "", str(m.get("HOUSE_TY") or ""))), "top": n(m.get("LTTOT_TOP_AMOUNT")),
                      "hh": (m.get("SUPLY_HSHLDCO") or 0) + (m.get("SPSPLY_HSHLDCO") or 0)} for m in mdl]
            rows.append({"kind": kind, "type": d.get("HOUSE_SECD_NM"), "sub": d.get("HOUSE_DTL_SECD_NM"), "name": d.get("HOUSE_NM"), "addr": d.get("HSSPLY_ADRES"),
                         "area": d.get("SUBSCRPT_AREA_CODE_NM"), "hh": d.get("TOT_SUPLY_HSHLDCO") or sum(t["hh"] for t in types),
                         "pub": d.get("RCRIT_PBLANC_DE"), "rcpt0": d.get("RCEPT_BGNDE") or d.get("GNRL_RCEPT_BGNDE") or d.get("SPSPLY_RCEPT_BGNDE"),
                         "rcpt1": d.get("RCEPT_ENDDE") or d.get("GNRL_RCEPT_ENDDE") or d.get("SPSPLY_RCEPT_ENDDE"), "win": d.get("PRZWNER_PRESNATN_DE"),
                         "move": d.get("MVN_PREARNGE_YM"), "url": d.get("PBLANC_URL"), "priceCap": d.get("PARCPRC_ULS_AT"), "types": types})
            time.sleep(0.05)
    rows.sort(key=lambda r: r.get("rcpt0") or "", reverse=True)
    save("subscribe.json", {"rows": rows})


def main():
    if not K:
        print("DATA_GO_KR_KEY 없음")
        return
    for fn in (subscribe, regions):
        try:
            fn()
        except Exception:  # noqa: BLE001
            traceback.print_exc()


if __name__ == "__main__":
    main()
