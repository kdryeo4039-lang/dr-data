"""공통: HTTP 요청(재시도), JSON 저장, 시간."""
import json, os, time, datetime as dt
import requests, sys, urllib.parse


# 공개 저장소의 Actions 로그에 API 키가 찍히지 않게: 출력 전체에서 키(원문·URL 인코딩)를 *** 로 바꿈
# (requests 오류 메시지나 traceback에 키가 든 URL이 섞여 나오는 경우까지 막음)
def _secret_forms():
    out = set()
    for k in ("DART_KEY", "DATA_GO_KR_KEY", "NTFY_TOPIC", "FINNHUB_KEY", "RONE_KEY", "ECOS_KEY", "KOSIS_KEY"):
        v = os.environ.get(k)
        if v and len(v) >= 6:
            out |= {v, urllib.parse.quote(v), urllib.parse.quote(v, safe=""), urllib.parse.quote_plus(v)}
    return sorted(out, key=len, reverse=True)


class _Scrub:
    def __init__(self, s): self._s, self._f = s, _secret_forms()
    def write(self, t):
        for f in self._f: t = t.replace(f, "***")
        return self._s.write(t)
    def __getattr__(self, n): return getattr(self._s, n)


if not isinstance(sys.stdout, _Scrub):
    sys.stdout, sys.stderr = _Scrub(sys.stdout), _Scrub(sys.stderr)

UA = {"User-Agent": "Mozilla/5.0 (DR-Desk personal data collector; contact: kdryeo4039-lang@github)"}
DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
KST = dt.timezone(dt.timedelta(hours=9))


def get(url, *, params=None, headers=None, tries=3, timeout=20, as_json=False):
    h = dict(UA)
    if headers:
        h.update(headers)
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=h, timeout=timeout)
            if r.status_code == 429 or r.status_code >= 500:
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r.json() if as_json else r.text
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{url} 실패: {str(last).split('?')[0]}")   # 쿼리(키 포함)는 오류 메시지에서 뺌


def save(name, obj):
    os.makedirs(DATA, exist_ok=True)
    obj = {"updated": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"), **obj}
    path = os.path.join(DATA, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    print("saved", path, os.path.getsize(path), "bytes")


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default
