# 연구 코드 (강사 자리 백테스트)

데이터(강사 자리 숫자·매매 장부·CPR 라벨)는 유료 멤버십에서 나온 것이라 여기 없음.
Claude 프로젝트 문서 `claude/인수인계_연구데이터_2026-12.md`에 JSON으로 보관.
그 JSON을 data/ 폴더에 파일로 풀고 `review_pkg`와 같은 구조로 돌리면 됨:

- botbt2.mjs — 봇(worker.mjs의 sheet·structStop·coreState) 그대로 과거 자리에 돌림. env: DATA, POSTS, LABELS, HB(하드 손절 폭), NOKILL, DUMP, OUT
- gap.py — 강사 실제 매매 vs 봇 건당 R 분해 (ledger.py 필요)
- hold.py — 1차 익절 뒤 나머지 청산 방식 비교 (4R/6R/8R/녹색선/반대 CPR)
- cand.py · enrich2.py · mkob.py — 기계 후보선이 강사 자리와 겹치는지, 4H OB 기계 자리
