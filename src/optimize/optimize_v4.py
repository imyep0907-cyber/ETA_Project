"""
E-T-A 배치 최적화  v4 — 제약을 갖춘 할당 최적화
2026.12.18

v3 는 피부진단 하나만 배치해서 결정변수가 1개, 제약이 0개였다.
7개 완전탐색이라 최적화라고 부를 수 없었다. v4 에서 되돌린다.

────────────────────────────────────────────────────────────────
 모형
────────────────────────────────────────────────────────────────

  집합    I   기능 10개 (현행 퀵메뉴 타일 — 피부진단 포함)
          P   진입점 7개

  결정변수
          x_ip ∈ {0,1}    기능 i 를 진입점 p 에 두면 1
          y_ip ∈ {0,1}    그중 스크롤 없이 보이는 자리면 1

  목적    min  Σ w_i · T_i(x)
               i

          T_i = 포리징 기대 발견시간

                T_i = Σ   [ nav_q·TAP + scent_q · n_q(x) · k ]
                      q≼p
                    + ( 1 − scent_p · v_i ) · MISS

                q≼p : scent 가 p 이상인 진입점들 (사용자가 먼저 여는 곳)
                n_q(x) : 그 화면에서 훑어야 할 항목 수 — 배치에 따라 변한다
                v_i : 보이는 자리면 1, 아니면 PS (가로스크롤까지 할 확률)

  제약
   (1)    Σ_p x_ip = 1          ∀i      각 기능은 정확히 한 진입점에
   (2)    Σ_i x_ip ≤ cap_p      ∀p      진입점 용량
   (3)    Σ_i y_ip ≤ vis_p      ∀p      가시 자리 수
   (4)    y_ip ≤ x_ip           ∀i,p

  (3)이 2차가 가르쳐준 제약이다. 올리브영 홈은 scent 1위인데 가시 자리가
  모자라서 피부진단이 스크롤 밖으로 밀렸다. 용량은 있었지만 가시 용량이 없었다.
  v1 에는 이 제약이 아예 없었다.

  왜 조합최적화인가
    n_q(x) 때문에 한 진입점에 많이 몰면 그 화면을 지나는 모든 기능의 비용이
    같이 오른다. 기능들이 서로 영향을 주므로 분해되지 않는다.
    (1)(2)(3) 아래 10개를 7곳에 배치 → 7^10 ≈ 2.8억. 담금질로 근사한다.

────────────────────────────────────────────────────────────────
 두 판: scent 를 무엇으로 볼 것인가
────────────────────────────────────────────────────────────────

  a 판  scent_p = assoc[p]              평정표 문항1
                                        "이 화면에 피부진단이 있을 것 같다"
                                        = 어디를 열어볼까 (포함 기대)

  b 판  scent_p = A_screens[피부진단][p] 평정표 축문항
                                        = 성격이 닮았나 (개념 유사)

  두 지표는 순위가 거의 반대다.
      assoc    올영홈 0.788 > 검색 0.675 > … > 올영매장 0.237
      A_screens 올영매장 0.466 > 좋아요 0.443 > … > 올영홈 0.000

  어느 쪽이 발견시간을 설명하는지는 아직 모른다. 3차에서 가를 문제다.
  둘을 섞어 쓰면 안 된다 — 그래서 한 파일에서 따로 돌린다.

실행:
  python optimize_v4.py                 두 판 비교
  python optimize_v4.py --mode a        a 판만
  python optimize_v4.py --iters 200000  더 오래 담금질
"""
import argparse
import json
import os
import numpy as np

# ── 기능 (현행 퀵메뉴 10개) ─────────────────────────────────────
ITEMS = ['메이크업', '스킨케어', '뷰티소품', '바디케어', '마스크팩',
         '올영신상', '럭스에딧', '맨즈에딧', '월경관리', '피부진단']
# 중요도 — v1 의 선언값 유지. 피부진단을 중점 기능으로 본다.
W = dict(zip(ITEMS, [1.0, 1.0, 0.7, 0.7, 0.6, 1.0, 1.0, 1.0, 1.0, 2.0]))

PATCHES = ['올영홈', '배러홈', '마이', '카테고리', '검색', '올영매장', '좋아요']

# ── 평정표 실측 ────────────────────────────────────────────────
ASSOC_DEFAULT = {'올영홈': 0.788, '배러홈': 0.475, '마이': 0.650,
                 '카테고리': 0.650, '검색': 0.675, '올영매장': 0.237, '좋아요': 0.000}
ASIM_DEFAULT = {'올영홈': 0.000, '배러홈': 0.227, '마이': 0.252,
                '카테고리': 0.227, '검색': 0.285, '올영매장': 0.466, '좋아요': 0.443}

# ── 진입점 속성 (선언값 — 3차에서 실측 교체) ───────────────────
NAV  = {'올영홈': 0, '배러홈': 1, '마이': 1, '카테고리': 1,
        '검색': 1, '올영매장': 2, '좋아요': 2}        # 도달 탭 수
CAP  = {'올영홈': 10, '배러홈': 10, '마이': 6, '카테고리': 20,
        '검색': 4, '올영매장': 4, '좋아요': 6}         # 우리가 쓸 수 있는 자리
VIS  = {'올영홈': 5, '배러홈': 5, '마이': 4, '카테고리': 10,
        '검색': 4, '올영매장': 4, '좋아요': 4}         # 그중 스크롤 없이 보이는 수
BASE = {'올영홈': 0, '배러홈': 0, '마이': 6, '카테고리': 10,
        '검색': 4, '올영매장': 2, '좋아요': 4}         # 이미 그 화면에 있는 항목 수

TAP, K, PS, MISS = 1.2, 0.25, 0.15, 30.0

# 현행 배치 — 전부 퀵메뉴(올영홈). 실제 타일 순서가 가시성을 정한다.
# 피부진단은 10번째라 가로스크롤 밖이다. 중요도가 높아도 보이지 않는다.
CURRENT = {it: '올영홈' for it in ITEMS}
CURRENT_ORDER = ['메이크업', '스킨케어', '뷰티소품', '바디케어', '마스크팩',
                 '올영신상', '럭스에딧', '맨즈에딧', '월경관리', '피부진단']


def load(path='inputs.json'):
    if os.path.exists(path):
        d = json.load(open(path, encoding='utf-8'))
        return d['assoc'], d['A_screens']['피부진단']
    return ASSOC_DEFAULT, ASIM_DEFAULT


def scent_for(item, patch, assoc, asim, mode):
    """기능 item 이 진입점 patch 에 있을 것 같은 정도."""
    if mode == 'b' and item == '피부진단':
        return asim[patch]
    return assoc[patch]


def visible_set(assign, order=None):
    """진입점 안에서 앞자리 vis_p 개만 스크롤 없이 보인다.

       order 가 주어지면 그 순서대로 (현행 배치의 실제 타일 순서).
       없으면 중요도 큰 기능이 앞자리를 가져간다 — 배치가 정해지면 y 가
       이렇게 결정되므로 결정변수에서 뺄 수 있다."""
    key = (lambda i: order.index(i)) if order else (lambda i: -W[i])
    vis = {}
    for p in PATCHES:
        here = sorted([i for i, q in assign.items() if q == p], key=key)
        for rank, i in enumerate(here):
            vis[i] = 1 if rank < VIS[p] else 0
    return vis


def total_cost(assign, assoc, asim, mode, detail=False, order=None):
    """Σ w_i · T_i(x).  제약 위반이면 inf.
       order: 현행 배치처럼 가시성이 타일 순서로 정해질 때 그 순서."""
    cnt = {p: sum(1 for q in assign.values() if q == p) for p in PATCHES}
    for p in PATCHES:
        if cnt[p] > CAP[p]:
            return (np.inf, {}) if detail else np.inf

    n = {p: BASE[p] + cnt[p] for p in PATCHES}      # 그 화면에서 훑을 항목 수
    vis = visible_set(assign, order)
    total, per = 0.0, {}

    for i, p in assign.items():
        sc = {q: scent_for(i, q, assoc, asim, mode) for q in PATCHES}
        order = sorted(PATCHES, key=lambda q: -sc[q])
        cost = 0.0
        for q in order:
            cost += NAV[q]*TAP + sc[q]*n[q]*K
            if q == p:
                v = 1.0 if vis[i] else PS
                cost += (1 - sc[p]*v) * MISS
                break
        else:
            cost += MISS
        per[i] = cost
        total += W[i] * cost
    return (total, per) if detail else total


def solve(assoc, asim, mode, iters=80000, seed=0):
    """담금질. 이웃 = 한 기능을 다른 진입점으로 옮기거나 둘을 맞바꾸기."""
    rng = np.random.default_rng(seed)
    cur = {it: PATCHES[rng.integers(len(PATCHES))] for it in ITEMS}
    while not np.isfinite(total_cost(cur, assoc, asim, mode)):
        cur = {it: PATCHES[rng.integers(len(PATCHES))] for it in ITEMS}

    cc = total_cost(cur, assoc, asim, mode)
    best, bo = dict(cur), cc

    for t in range(iters):
        T = max(1e-3, 3.0*(1 - t/iters))
        nxt = dict(cur)
        if rng.random() < 0.7:                        # 이동
            i = ITEMS[rng.integers(len(ITEMS))]
            nxt[i] = PATCHES[rng.integers(len(PATCHES))]
        else:                                          # 교환
            a, b = rng.choice(len(ITEMS), 2, replace=False)
            ia, ib = ITEMS[a], ITEMS[b]
            nxt[ia], nxt[ib] = nxt[ib], nxt[ia]
        nc = total_cost(nxt, assoc, asim, mode)
        if not np.isfinite(nc):
            continue
        if nc < cc or rng.random() < np.exp(-(nc-cc)/T):
            cur, cc = nxt, nc
            if cc < bo:
                best, bo = dict(cur), cc
    return best, bo


def show(name, assign, val, assoc, asim, mode, order=None):
    _, per = total_cost(assign, assoc, asim, mode, detail=True, order=order)
    vis = visible_set(assign, order)
    print(f'\n  {name}   목적함수 {val:.1f}')
    print(f"  {'진입점':<9}{'기능 (O=보임)':<44}{'자리':>6}")
    print('  ' + '-' * 60)
    for p in PATCHES:
        here = sorted([i for i, q in assign.items() if q == p], key=lambda i: -W[i])
        if not here:
            continue
        tag = ' '.join(f"{i}{'O' if vis[i] else 'X'}" for i in here)
        print(f'  {p:<9}{tag:<44}{len(here)}/{CAP[p]:>2} (보임 {VIS[p]})')
    print(f"  → 피부진단: {assign['피부진단']} "
          f"{'보임' if vis['피부진단'] else '스크롤 밖'} · {per['피부진단']:.1f}초")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=['a', 'b', 'both'], default='both')
    ap.add_argument('--iters', type=int, default=80000)
    ap.add_argument('--inputs', default='inputs.json')
    a = ap.parse_args()

    assoc, asim = load(a.inputs)

    print('=' * 64)
    print(f' v4 — 제약을 갖춘 할당 최적화   기능 {len(ITEMS)}개 · 진입점 {len(PATCHES)}개')
    print(f' 제약: 각 기능 1곳(1) · 용량 cap_p(2) · 가시 자리 vis_p(3)')
    print('=' * 64)

    modes = ['a', 'b'] if a.mode == 'both' else [a.mode]
    label = {'a': 'a판  scent = assoc (어디를 열어볼까)',
             'b': 'b판  scent = A_screens (성격이 닮았나)'}
    out = {}
    for m in modes:
        cur_v = total_cost(CURRENT, assoc, asim, m, order=CURRENT_ORDER)
        sol, val = solve(assoc, asim, m, iters=a.iters)
        out[m] = (sol, val, cur_v)
        print('\n' + '─' * 64)
        print(f' {label[m]}')
        show('현행 (전부 퀵메뉴)', CURRENT, cur_v, assoc, asim, m, order=CURRENT_ORDER)
        show('최적해', sol, val, assoc, asim, m)
        print(f'\n  개선 {cur_v:.1f} → {val:.1f}  ({(1-val/cur_v)*100:.0f}% 감소)')

    if len(modes) == 2:
        sa, sb = out['a'][0], out['b'][0]
        same = sum(1 for i in ITEMS if sa[i] == sb[i])
        print('\n' + '=' * 64)
        print(f" 두 판 비교")
        print(f"   피부진단 위치   a판 {sa['피부진단']}   b판 {sb['피부진단']}")
        print(f"   10개 중 같은 자리로 간 기능: {same}개")
        print('   → 어느 지표가 발견시간을 설명하는지는 3차에서 가린다.')
        print('     섞어 쓰면 안 된다. 두 판의 답이 다르면 그 자체가 발표 재료다.')
        print('=' * 64)


if __name__ == '__main__':
    main()
