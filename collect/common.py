"""공통: HTTP 요청(재시도), JSON 저장, 시간."""
import json, os, time, datetime as dt
import requests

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
    raise RuntimeError(f"{url} 실패: {last}")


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
