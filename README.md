# dr-data

DR 데스크용 데이터 수집 저장소. GitHub Actions가 매일 공개 데이터를 모아 `data/`에 JSON으로 올리고, DR 데스크(브라우저 파일)가 읽어 갑니다.

| 파일 | 내용 | 출처 |
|---|---|---|
| `data/regime.json` | 시장 레짐 — 이평선 위 비율, ADR 20, 신고-신저, 지수, VIX | 네이버 금융, Yahoo Finance, Cboe |
| `data/f13.json` | 13F 신규·증량·정리 | SEC EDGAR |

- 실행: 평일 16:40 KST(한국장 뒤), 07:20 KST(미국장 뒤). Actions 탭 → collect → Run workflow로 수동 실행도 됩니다.
- API 키는 Settings → Secrets and variables → Actions에만 넣습니다. 코드에는 키가 없습니다.
- 개인 학습용. 투자 판단의 근거가 아닙니다.
