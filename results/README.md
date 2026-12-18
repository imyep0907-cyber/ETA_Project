# results

## 1차 — 설문 시각화

`01_funnel.png` … `05_intent.png` — `src/survey_viz.py` 산출물

## 2차 (2026-12-09) — `2nd/`

| 파일 | 내용 |
|---|---|
| `quality.csv` | 녹화 20개의 품질. 유효율·추정유효율·t0 추정 |
| `recordings.csv` | 녹화 기본 정보 + 스톱워치 대조 |
| `fixations.csv` | 고시점 좌표 695개 (TAVE 6·8만 — 나머지는 좌표 열 없음) |
| `inputs.json` | 모형 입력 상수. assoc, A_screens, 폰 규격 |

`preprocess_2nd.ipynb` 가 만든다.

### 읽을 때 주의

- **추정유효율은 순위용이다.** 실측 대비 체계적으로 낮게 나오므로
  0.70 같은 고정 기준선에 그대로 넣으면 멀쩡한 녹화가 탈락한다.
- **`assoc` 과 `A_screens` 는 다른 것을 잰다.** 문항1(어디를 열어볼까) vs
  축문항(성격이 닮았나). 순위상관 −0.664 로 거의 반대다. 섞어 쓰면 안 된다.
- `A_screens` 는 진입점 8개 기준이고 `optimize_v1.py` 의 `A` 는 타일 10개 기준이다.
