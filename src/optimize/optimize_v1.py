"""
E-T-A 배치 최적화 — 세 가지 목적함수
2026.11

(v1 — 기존 optimize.py 그대로. 버전 기록을 위해 이름만 바꿨다.)

Dayama, Shiripour, Oulasvirta, Ivanko, Karrenbauer (2020)
"Foraging-based Optimization of Menu Systems" (arXiv:2005.01292) 의 틀을 우리 문제로 옮긴 것.

  논문                               우리
  ─────────────────────────────────────────────────────────────
  Fitts' law 로 계산한 접근시간 t_i    아이트래킹으로 측정한 TTFF   ← 우리 기여
  언어적 연관 점수 A_ij               RGT 인지 유사도              ← 우리 기여
  탭·그룹이 접혀 있어 안 보임          가로 스크롤 밖
  사용 빈도 F_i                      중요도 w_i

  L1  선형 할당      min Σ w_i·c_ij·x_ij
  L2  두 갈래 목적   L1 − λa·Σ A_ik·근접(j,l)·x_ij·x_kl        (논문 Eq.1 의 변형, QAP)
  L3  포리징        가시권을 patch 로 보고 sample–discard–explore 비용을 합산 (논문 Eq.2 의 변형)

  python optimize_v1.py              세 목적함수를 모두 풀어 비교
  python optimize_v1.py --cols 15    가려진 열까지 포함한 전체 격자
"""
import argparse
import numpy as np

ROWS = 2
SCROLL_COST = 1.4      # 한 화면 밀 때 드는 시간(초). 2차에서 실측해 교체할 것
MISS_PENALTY = 30.0    # 끝내 못 찾았을 때의 페널티(초)
WINDOW = 5             # 한 화면에 보이는 열 수


# ───────────────────────────────────────────── 격자
def make_grid(ncols):
    """자리 번호 j → (행, 열, 몇 번 스크롤해야 보이는가)"""
    pos = []
    for r in range(1, ROWS+1):
        for c in range(1, ncols+1):
            pos.append(dict(j=len(pos), row=r, col=c, patch=(c-1)//WINDOW))
    return pos


def proximity(pos):
    """자리 간 근접도. 격자 거리의 역수 — 가까울수록 크다."""
    n = len(pos)
    P = np.zeros((n, n))
    for a in range(n):
        for b in range(n):
            if a == b: continue
            d = abs(pos[a]['row']-pos[b]['row']) + abs(pos[a]['col']-pos[b]['col'])
            P[a, b] = 1.0 / d
    return P


# ───────────────────────────────────────────── 비용
def base_cost(pos, b_col, b_row, intercept, p_found=None):
    """c[j] = 자리 j의 기대 발견 비용(초).  측정 모형의 계수에서 나온다.
       p_found 가 있으면 (발견확률 × 시간) + (미발견확률 × 페널티)"""
    n = len(pos); c = np.zeros(n)
    for j, p in enumerate(pos):
        ET = np.exp(intercept + b_col*(p['col']-1) + b_row*(p['row']-1))
        if p_found is None:
            c[j] = ET
        else:
            pr = p_found(p['row'], p['col'])
            c[j] = pr*ET + (1-pr)*MISS_PENALTY
    return c


# ───────────────────────────────────────────── L1  선형 할당
def L1(C, w):
    """min Σ w_i · c_ij · x_ij      제약 없는 할당 → 헝가리안으로 정확해"""
    from scipy.optimize import linear_sum_assignment
    M = np.outer(w, C)                       # M[i][j] = w_i · c_j
    r, cidx = linear_sum_assignment(M)
    return dict(zip(r, cidx)), M[r, cidx].sum(), M


# ───────────────────────────────────────────── L2  두 갈래 목적 (QAP)
def L2(M, A, P, lam=4.0, iters=60000, seed=0):
    """L1 − λa · Σ_{i<k} A_ik · P[j][l]      인지적으로 가까운 요소는 물리적으로도 가깝게.
       A = RGT 유사도,  P = 자리 근접도.  담금질로 근사."""
    n = M.shape[0]; npos = M.shape[1]
    rng = np.random.default_rng(seed)

    def obj(perm):
        lin = sum(M[i][perm[i]] for i in range(n))
        quad = sum(A[i][k]*P[perm[i]][perm[k]] for i in range(n) for k in range(i+1, n))
        return lin - lam*quad

    perm = list(rng.permutation(npos))[:n]
    best, bo, cur = perm[:], obj(perm), obj(perm)
    for t in range(iters):
        T = max(1e-3, 2.0*(1 - t/iters))
        a, b = rng.integers(0, n, 2)
        if a == b: continue
        p2 = perm[:]; p2[a], p2[b] = p2[b], p2[a]
        o2 = obj(p2)
        if o2 < cur or rng.random() < np.exp(-(o2-cur)/T):
            perm, cur = p2, o2
            if cur < bo: best, bo = perm[:], cur
    return {i: best[i] for i in range(n)}, bo


# ───────────────────────────────────────────── L3  포리징
def expectation(A, assign, pos, i, patch):
    """사용자가 'patch 안에 i가 있겠다'고 기대하는 정도.
       그 patch에서 보이는 요소들 중 i와 가장 비슷한 것이 기대를 끌어올린다 (논문의 lead element 역할)."""
    vis = [k for k, j in assign.items() if pos[j]['patch'] == patch and k != i]
    if not vis: return 0.0
    return float(max(A[i][k] for k in vis))


def forage_cost(assign, pos, c_pos, w, A, scroll=SCROLL_COST, miss=MISS_PENALTY):
    """sample–discard–explore.
       사용자는 patch 0,1,2… 를 차례로 본다. 각 patch에서 기대 E 만큼 탐색하고 아니면 건너뛴다.

         앞선 patch들 : 스크롤 비용 + E·(헛탐색 비용)        ← false positive
         목표 patch   : 도달 비용 + E·(목표까지 탐색)        ← true positive
         건너뛸 확률  : (1−E)·미발견 페널티                  ← false negative
    """
    npatch = max(p['patch'] for p in pos) + 1
    size = [sum(1 for p in pos if p['patch'] == q) for q in range(npatch)]
    total = 0.0
    for i, j in assign.items():
        tp = pos[j]['patch']
        cost = 0.0
        for q in range(tp):                              # 지나쳐 온 patch들
            E = expectation(A, assign, pos, i, q)
            cost += scroll + E * size[q] * 0.25          # 헛되이 훑은 시간
        cost += scroll * tp                              # 목표 patch까지 가는 스크롤
        Etp = expectation(A, assign, pos, i, tp)
        cost += Etp * c_pos[j]                           # 찾아낸 경우
        cost += (1 - Etp) * miss                         # 그 patch를 건너뛴 경우
        total += w[i] * cost
    return total


def L3(pos, c_pos, w, A, iters=40000, seed=0):
    n = len(w); npos = len(pos)
    rng = np.random.default_rng(seed)
    perm = list(rng.permutation(npos))[:n]
    f = lambda pm: forage_cost({i: pm[i] for i in range(n)}, pos, c_pos, w, A)
    best, bo, cur = perm[:], f(perm), f(perm)
    for t in range(iters):
        T = max(1e-3, 3.0*(1 - t/iters))
        a, b = rng.integers(0, n, 2)
        if a == b: continue
        p2 = perm[:]; p2[a], p2[b] = p2[b], p2[a]
        o2 = f(p2)
        if o2 < cur or rng.random() < np.exp(-(o2-cur)/T):
            perm, cur = p2, o2
            if cur < bo: best, bo = perm[:], cur
    return {i: best[i] for i in range(n)}, bo


# ───────────────────────────────────────────── 출력
def show(sol, pos, names, ncols, title):
    g = [['·']*ncols for _ in range(ROWS)]
    for i, j in sol.items():
        g[pos[j]['row']-1][pos[j]['col']-1] = names[i]
    print(f'\n  {title}')
    for r in range(ROWS):
        line = ' '.join(f'{x:^9}' for x in g[r][:WINDOW])
        rest = ' '.join(f'{x:^9}' for x in g[r][WINDOW:])
        print('    ' + line + ('  ┊ ' + rest if rest.strip() else ''))
    if ncols > WINDOW:
        print(f'    {"":^{WINDOW*10}}  ┊ ← 여기부터 스크롤해야 보임')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--cols', type=int, default=5, help='열 수 (5=보이는 범위만, 15=전체 격자)')
    ap.add_argument('--lam', type=float, default=4.0, help='L2 의 연관 가중치')
    a = ap.parse_args(argv)

    pos = make_grid(a.cols); npos = len(pos)
    names = ['메이크업','스킨케어','뷰티소품','바디케어','마스크팩',
             '올영신상','럭스에딧','맨즈에딧','월경관리','스킨스캔']
    if npos > 10: names += [f'요소{k}' for k in range(11, npos+1)]
    names = names[:npos]
    n = len(names)

    # 측정 모형에서 온 계수 (pipeline.py 의 합성 데이터 추정치)
    FIT = dict(intercept=1.489, b_col=0.188, b_row=0.421)
    pf = lambda r, c: 1/(1+np.exp(-(4.539 - 0.849*(c-1) - 0.665*(r-1))))
    c_pos = base_cost(pos, FIT['b_col'], FIT['b_row'], FIT['intercept'], p_found=pf)

    w = np.ones(n); w[:5] = [1.0,1.0,.7,.7,.6]
    if n >= 10: w[9] = 2.0                      # 스킨스캔을 중요 기능으로 가정

    rng = np.random.default_rng(1)              # RGT 유사도 (평정표 나오면 교체)
    A = rng.random((n, n)); A = (A+A.T)/2; np.fill_diagonal(A, 0)
    if n >= 10:                                 # 스킨스캔 ↔ 스킨케어·마스크팩을 가깝게 심어둠
        for k in (1, 4): A[9][k] = A[k][9] = 0.95

    P = proximity(pos)

    print('═'*70)
    print(f' 자리 {npos}개 ({ROWS}행 × {a.cols}열)   요소 {n}개   보이는 범위 {WINDOW}열')
    print(f' 자리별 기대비용(초):', '  '.join(f'{c_pos[j]:.1f}' for j in range(min(npos, 10))), '...')
    print('═'*70)

    s1, v1, M = L1(c_pos, w)
    show(s1, pos, names, a.cols, f'L1  선형 할당              {v1:8.2f}')
    print('      중요한 요소를 싼 자리로. 제약이 없으면 사실상 정렬과 같다.')

    s2, v2 = L2(M, A, P, lam=a.lam)
    show(s2, pos, names, a.cols, f'L2  + 인지적 인접 (QAP)     {v2:8.2f}')
    print(f'      RGT로 가까운 요소끼리 붙인다. λa={a.lam}. 정렬로는 못 푸는 문제가 된다.')

    s3, v3 = L3(pos, c_pos, w, A)
    show(s3, pos, names, a.cols, f'L3  포리징                 {v3:8.2f}')
    print('      가시권을 patch로 보고, 사용자가 그 patch를 탐색할지 건너뛸지까지 비용에 넣는다.')

    print('\n' + '─'*70)
    print(' 세 답이 다르면 목적함수 선택이 결과를 바꾼다는 뜻이고, 그 자체가 발표 재료다.')
    if a.cols > WINDOW:
        hid = sum(1 for i, j in s3.items() if pos[j]['patch'] > 0)
        print(f' L3 에서 가시권 밖으로 밀려난 요소: {hid}개 — 포리징은 "안 보이면 안 찾는다"를 반영한다.')
    print(' ※ A(RGT 유사도)와 w(중요도)는 아직 가짜다. 평정표와 안건 ②가 정해지면 교체할 것.')
    print('═'*70)


if __name__ == '__main__':
    main()
