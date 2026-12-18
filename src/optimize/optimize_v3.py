"""
E-T-A 배치 최적화  v3 — patch 를 진입점으로 재정의한 포리징 모형
2026.12.18

v1 과 뭐가 다른가 ───────────────────────────────────────────────

                 v1                          v3
  배치 결정      타일을 격자 어느 칸에        피부진단을 어느 진입점에
  patch         스크롤 창 (열 5개 묶음)      진입점 (올영홈/카테고리/…)
  scent (A)     rng.random() — 가짜          평정표 문항1 실측
  검증           없음                        2차 A/C 순서 재현으로 확인

왜 바꿨나
  2차에서 퀵메뉴 안 이동(B)은 효과가 없었고 진입점 변경(C)은 효과가 있었다.
  즉 발견시간을 가르는 단위는 "격자 칸"이 아니라 "진입점"이다.
  포리징 이론의 patch 가 바로 그 단위다.

모형 ───────────────────────────────────────────────────────────

  사용자는 scent 높은 진입점부터 차례로 연다.
  각 진입점에서 scent 확률만큼 내부를 훑어본다.

      T(p) = Σ   [ 진입비용_q + scent_q · 항목수_q · k ]      지나친 화면들
           q≤p
           + (1 − scent_p · 가시성_p) · MISS                  못 찾은 경우

  scent_p 가 높아도 그 화면 안에서 안 보이면(가로스크롤 등) 못 찾는다.
  이게 "가짜 patch" — 올리브영 홈이 정확히 그 경우다.
  scent 1위(0.788)인데 2차에서 가장 느렸다.

선언값 주의 ────────────────────────────────────────────────────
  NAV, SIZE, VIS 와 상수 k, PS 는 프로토타입 구조에서 센 값이다. 실측이 아니다.
  그래서 이 모형의 결과는 **절대 시간이 아니라 순위**로 읽어야 한다.
  sensitivity() 가 상수를 흔들어도 순위가 유지되는지 확인한다.

실행:
  python optimize_v3.py                  순위 + 2차 대조
  python optimize_v3.py --sensitivity    상수 민감도
"""
import argparse
import json
import os

# ── 평정표 실측 scent (문항1, 조별 사후층화 보정) ──────────────
ASSOC_DEFAULT = {
    '올영홈': 0.788, '배러홈': 0.475, '마이': 0.650, '카테고리': 0.650,
    '검색': 0.675, '올영매장': 0.237, '좋아요': 0.000,
}

# ── 진입점 속성 (선언값 — 3차에서 실측 교체 대상) ──────────────
NAV  = {'올영홈': 0, '배러홈': 1, '마이': 1, '카테고리': 1,
        '검색': 1, '올영매장': 2, '좋아요': 2}          # 도달까지 탭 수
SIZE = {'올영홈': 10, '배러홈': 10, '마이': 12, '카테고리': 20,
        '검색': 8, '올영매장': 6, '좋아요': 10}          # 훑어야 할 항목 수
VIS  = {'올영홈': 0, '배러홈': 0, '마이': 1, '카테고리': 1,
        '검색': 1, '올영매장': 1, '좋아요': 1}           # 스크롤 없이 보이나

TAP  = 1.2      # 탭 한 번 (초)
K    = 0.25     # 항목 하나 훑는 시간 (초) — v1 의 forage_cost 상수 유지
PS   = 0.15     # 안 보일 때 사용자가 가로스크롤까지 할 확률
MISS = 30.0     # 끝내 못 찾았을 때 페널티 (초)

PATCHES = list(NAV)

# 2차 실측 (진행자 스톱워치 중앙값)
OBS_2ND = {'올영홈': 52, '카테고리': 24}


def load_assoc(path='inputs.json'):
    """inputs.json 이 옆에 있으면 거기서, 없으면 기본값."""
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            return json.load(f)['assoc']
    return ASSOC_DEFAULT


def T(p, assoc, k=K, ps=PS):
    """피부진단을 진입점 p 에 뒀을 때의 기대 발견시간(초)."""
    order = sorted(PATCHES, key=lambda q: -assoc[q])     # scent 높은 순
    cost = 0.0
    for q in order:
        cost += NAV[q]*TAP + assoc[q]*SIZE[q]*k          # 열고 (확률적으로) 훑는다
        if q == p:
            vis = VIS[p] if VIS[p] else ps               # 안 보이면 스크롤해야
            return cost + (1 - assoc[p]*vis) * MISS
    return cost + MISS


def rank(assoc, k=K, ps=PS):
    return sorted(PATCHES, key=lambda q: T(q, assoc, k, ps))


def show(assoc):
    print('=' * 64)
    print(' v3 — 피부진단을 어느 진입점에 둘 것인가')
    print('=' * 64)
    print(f"\n{'순위':<5}{'진입점':<10}{'scent':>8}{'항목수':>7}{'보임':>6}{'예측시간':>10}")
    print('-' * 64)
    for i, q in enumerate(rank(assoc), 1):
        mark = '  ← 현행' if q == '올영홈' else ''
        print(f"{i:<5}{q:<10}{assoc[q]:>8.3f}{SIZE[q]:>7}"
              f"{('O' if VIS[q] else 'X'):>6}{T(q, assoc):>9.1f}초{mark}")

    print('\n' + '-' * 64)
    print(' 2차 실측 대조')
    for q, obs in OBS_2ND.items():
        print(f"   {q:<8} 예측 {T(q, assoc):5.1f}초   실측 {obs:3d}초")
    ok = T('카테고리', assoc) < T('올영홈', assoc)
    print(f"   순서 재현: {'성공' if ok else '실패'}  (2차에서 카테고리가 더 빨랐다)")

    print('\n 읽는 법')
    print('   · 올리브영 홈은 scent 1위인데 순위는 중간이다.')
    print('     기대는 가장 높은데 그 안에서 안 보여서 못 찾는 "가짜 patch".')
    print('   · 절대 시간은 선언값에 의존한다. 순위로 읽을 것.')
    print('=' * 64)


def sensitivity(assoc):
    print('\n 민감도 — 상수를 흔들어도 순위가 버티나')
    print(f"\n{'k':>6}{'ps':>6}   {'1위':<8}{'2위':<8}{'꼴찌':<8}{'카테고리<올영홈':>14}")
    print('-' * 56)
    hit = tot = 0
    for k in (0.15, 0.25, 0.40):
        for ps in (0.05, 0.15, 0.30):
            r = rank(assoc, k, ps)
            ok = T('카테고리', assoc, k, ps) < T('올영홈', assoc, k, ps)
            hit += ok; tot += 1
            print(f'{k:>6.2f}{ps:>6.2f}   {r[0]:<8}{r[1]:<8}{r[-1]:<8}{("O" if ok else "X"):>14}')
    print('-' * 56)
    print(f' 2차 순서를 재현한 조합: {hit}/{tot}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--sensitivity', action='store_true')
    ap.add_argument('--inputs', default='inputs.json')
    a = ap.parse_args()

    assoc = load_assoc(a.inputs)
    show(assoc)
    if a.sensitivity:
        sensitivity(assoc)

    print('\n 3차에서 할 일')
    print('   1위로 나온 진입점에 피부진단을 두고 발견시간을 잰다.')
    print('   NAV·SIZE·VIS 를 선언값이 아니라 프로토타입에서 실측해 교체한다.')
    print('   파라미터를 2차에 다시 맞추지 말 것 — 고정한 채로 예측해야 검증이다.')


if __name__ == '__main__':
    main()
