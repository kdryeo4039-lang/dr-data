"""자동 피보 설정(W·L)별 결과 비교표: bt_res/W*_L*.json → bt_res/compare.md"""
import json, glob, re, collections, datetime as dt
KEY = ['지정가 미리 · 자리끝+½ATR · 날봉 방향만', '지정가 미리 · 1H 박스 바깥 · 날봉 방향만', '지정가 미리 · 1H 박스 바깥 · 반대 단타 ½R',
       '1H 마감 확인 · 1H 박스 바깥 + 자리 밖 마감 정리 · 날봉 방향만']
rows, out, span = [], [], {}
for f in sorted(glob.glob('bt_res/W*_L*.json'), key=lambda x: [int(v) for v in re.findall(r'\d+', x)]):
    d = json.load(open(f)); W, L = re.findall(r'W(\d+)_L(\d+)', f)[0]
    for r in d['cfg']:
        yr = collections.defaultdict(float)
        for t in r['trades_raw']:
            yr[dt.datetime.utcfromtimestamp(t['xT']).strftime('%Y')] += t['R']
        rows.append(dict(W=int(W), L=int(L), label=r['label'], raw=r['raw'], by={c: v.get('totR') for c, v in r['by'].items()},
                         side={s: v.get('totR') for s, v in r['side'].items()}, year={k: round(v, 1) for k, v in sorted(yr.items())},
                         top3=round(sum(sorted((t['R'] for t in r['trades_raw']), reverse=True)[3:]), 1)))
    span = d['span']
out.append('# 자동 피보 설정별 결과 (원R, 규칙 없이)\n')
out.append('기간: ' + ', '.join(f"{c} {dt.datetime.utcfromtimestamp(a):%Y-%m-%d}~{dt.datetime.utcfromtimestamp(b):%Y-%m-%d}" for c, (a, b) in span.items()) + '\n')
for k in KEY:
    out.append(f'\n## {k}\n')
    out.append('| W | L | 건수 | 승률 | 합계R | 평균R | PF | 최대낙폭 | 큰 3건 빼면 | 연도별 | 종목별 | 롱 / 숏 |')
    out.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in [x for x in rows if x['label'] == k]:
        a = r['raw']
        if not a.get('n'): out.append(f"| {r['W']} | {r['L']} | 0 | | | | | | | | | |"); continue
        out.append(f"| {r['W']} | {r['L']} | {a['n']} | {a['win']}% | {a['totR']:+.1f} | {a['avgR']:+.2f} | {a['pf']} | {a['maxDD_R']} | {r['top3']:+.1f} | "
                   + ' '.join(f"{y[2:]}:{v:+.0f}" for y, v in r['year'].items()) + ' | '
                   + ' '.join(f"{c[:3]}:{(v or 0):+.0f}" for c, v in r['by'].items()) + f" | {(r['side'].get('롱') or 0):+.0f} / {(r['side'].get('숏') or 0):+.0f} |")
open('bt_res/compare.md', 'w').write('\n'.join(out) + '\n')
json.dump(rows, open('bt_res/compare.json', 'w'), ensure_ascii=False)
print('\n'.join(out))
