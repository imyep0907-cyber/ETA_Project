# notebooks

## predict.ipynb — 2차 사전 예측 모형

2차 실험 **전에** "피부진단 진입점을 어느 화면에 두면 가장 빨리 찾는가"를 예측한다.
실험은 이 예측을 검증한다. 결과를 본 뒤에는 수정하지 않는다.

정보 포리징 이론(IFT)의 sample–discard–explore 틀을 화면 단위로 옮긴 것.

- Pirolli & Card (1999). Information foraging. *Psychological Review*, 106, 643.
- Fu & Pirolli (2007). SNIF-ACT. *Human-Computer Interaction*, 22, 355–412.
- Dayama et al. (2020). Foraging-based Optimization of Menu Systems. arXiv:2005.01292.

선행 연구와 다른 점은 두 입력이다. 연관 점수를 언어적 유사도 대신 **RGT 인지 유사도**로,
접근 시간을 Fitts' law 계산값 대신 **아이트래킹 실측**으로 쓴다.

### 예측 (2026-12-05 고정)

| 조건 | 기대 시간 | 발견율 |
|---|---|---|
| 마이 | 23초 | 86% |
| 카테고리 | 56초 | 60% |
| 홈2번 | 57초 | 57% |

조건당 3~4명이므로 1차 판정 지표는 **발견율**이다.

예측이 성립하는 조건은 둘이고, 둘 다 2차가 실제로 재는 값이다.

- `assoc['마이'] >= 0.50` — 평정표에서 나온다
- `p_attend < 0.75` (퀵메뉴 주목률) — 퀵메뉴 AOI에서 나온다

두 값이 위 범위에 들어왔는데도 마이가 이기지 않으면 모형이 틀린 것이다.
