"""
E-T-A 모델링 파이프라인  (측정 → 비용함수 → 최적 배치)
2026.11

2차 데이터가 들어오기 전에 전체 사슬이 돌아가는지 확인하는 용도.
지금은 합성 데이터로 돌고, 실제 데이터가 생기면 load_real() 하나만 바꿔 끼우면 된다.

  python pipeline.py              합성 데이터로 전 과정 실행
  python pipeline.py --n 40       참가자 수 변경
  python pipeline.py --qap        인지적 인접(RGT) 항까지 넣어 QAP로 풀기

필요: numpy pandas scipy statsmodels lifelines
"""
import argparse, warnings
import numpy as np, pandas as pd
warnings.filterwarnings('ignore')

ROWS, COLS = 2, 5                      # 2행 × 5열 = 자리 10개
NPOS = ROWS * COLS
ELEMS = ['메이크업','스킨케어','뷰티소품','바디케어','마스크팩',
         '올영신상','럭스에딧','맨즈에딧','월경관리','스킨스캔']
NELEM = len(ELEMS)
LIMIT = 15.0                           # 제한 시간(초) = 우측검열 시점

# 자리 번호 ↔ (행, 열)
def pos_rc(j):   return (j // COLS + 1, j % COLS + 1)
def rc_pos(r,c): return (r-1)*COLS + (c-1)

# ───────────────────────────────────────────── 1. 데이터
def make_synthetic(n_part=30, n_trial=5, seed=0):
    """설계대로 가짜 데이터 생성. 참값을 심어두고 나중에 복원되는지 본다."""
    rng = np.random.default_rng(seed)
    TRUE = dict(b0=1.25, b_col=0.17, b_row=0.30, sd_part=0.35, sd_elem=0.22, sd_eps=0.70)

    u = rng.normal(0, TRUE['sd_part'], n_part)      # 참가자 변량
    v = rng.normal(0, TRUE['sd_elem'], NELEM)       # 요소 변량

    rows = []
    for p in range(n_part):
        # 조건(회전) k: 요소 i가 자리 (i+k) % 10 에 놓인다
        ks = rng.permutation(NPOS)[:n_trial]
        targets = rng.permutation(NELEM)[:n_trial]   # 시행마다 찾을 요소를 바꾼다
        for k, i in zip(ks, targets):
            j = (i + k) % NPOS
            r, c = pos_rc(j)
            mu = (TRUE['b0'] + TRUE['b_col']*(c-1) + TRUE['b_row']*(r-1) + u[p] + v[i])
            T  = float(np.exp(mu + rng.normal(0, TRUE['sd_eps'])))
            rows.append(dict(pid=p, cond=k, elem=i, elem_name=ELEMS[i], pos=j, row=r, col=c,
                             T_true=T, found=int(T < LIMIT), T_obs=min(T, LIMIT)))
    return pd.DataFrame(rows), TRUE


def load_real(path):
    """실제 데이터로 바꿔 끼우는 자리.
    필요한 열: pid, elem, pos, row, col, found(0/1), T_obs(초, 미발견이면 제한시간)"""
    return pd.read_csv(path)


# ───────────────────────────────────────────── 2. 모형 ① 발견 확률
def fit_found(df):
    """P(발견) ~ 열 + 행 + (1|참가자) + (1|요소)   로지스틱 혼합효과"""
    from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
    d = df.copy(); d['c0'] = d.col - 1; d['r0'] = d.row - 1
    if d.found.nunique() < 2:                       # 전원 발견 / 전원 실패면 모형이 안 선다
        p = max(min(d.found.mean(), .999), .001)
        return None, {'Intercept': float(np.log(p/(1-p))), 'c0': 0.0, 'r0': 0.0}
    m = BinomialBayesMixedGLM.from_formula(
            'found ~ c0 + r0', {'pid': '0 + C(pid)', 'elem': '0 + C(elem)'}, d).fit_vb()
    fe = dict(zip(m.model.exog_names, m.fe_mean))
    return m, fe


# ───────────────────────────────────────────── 3. 모형 ② 발견 시간
def fit_time(df):
    """log T ~ 열 + 행,  미발견은 우측검열  (Weibull AFT)"""
    from lifelines import WeibullAFTFitter
    d = df[['T_obs','found','col','row']].copy()
    d['c0'] = d.col - 1; d['r0'] = d.row - 1
    d = d.drop(columns=['col','row'])
    aft = WeibullAFTFitter().fit(d, duration_col='T_obs', event_col='found')
    p = aft.params_['lambda_']
    return aft, dict(intercept=p.get('Intercept', np.nan),
                     b_col=p.get('c0', np.nan), b_row=p.get('r0', np.nan))


# ───────────────────────────────────────────── 4. 비용 행렬
def cost_matrix(fe_time, fe_found, w=None, M=None):
    """c[i][j] = 요소 i를 자리 j에 놓았을 때의 기대 비용(초).
       기대비용 = p·E[T] + (1−p)·M        p = 발견 확률, M = 미발견 페널티"""
    M = M if M is not None else LIMIT * 2
    C = np.zeros((NELEM, NPOS))
    for j in range(NPOS):
        r, c = pos_rc(j)
        ET = float(np.exp(fe_time['intercept'] + fe_time['b_col']*(c-1) + fe_time['b_row']*(r-1)))
        z  = fe_found.get('Intercept',0) + fe_found.get('c0',0)*(c-1) + fe_found.get('r0',0)*(r-1)
        p  = 1/(1+np.exp(-z))
        C[:, j] = p*ET + (1-p)*M
    if w is not None:                       # 요소 중요도 가중
        C = C * np.asarray(w).reshape(-1,1)
    return C


# ───────────────────────────────────────────── 5. 최적화
def solve_linear(C):
    """제약 없는 할당 — 헝가리안. 이 답이 '정렬'과 같으면 문제가 자명하다는 뜻."""
    from scipy.optimize import linear_sum_assignment
    r, c = linear_sum_assignment(C)
    return dict(zip(r, c)), C[r, c].sum()


def solve_milp(C, fixed=None, max_moves=None, current=None):
    """제약을 건 정수계획 (scipy의 HiGHS).
       fixed={요소:자리} 고정,  max_moves=현행 대비 이동 허용 칸 수"""
    from scipy.optimize import milp, LinearConstraint, Bounds
    n, m = NELEM, NPOS
    idx = lambda i, j: i*m + j
    c = C.reshape(-1).astype(float)

    A, lo, hi = [], [], []
    for i in range(n):                                  # 요소마다 자리 하나
        r = np.zeros(n*m); r[[idx(i,j) for j in range(m)]] = 1
        A.append(r); lo.append(1); hi.append(1)
    for j in range(m):                                  # 자리마다 요소 하나
        r = np.zeros(n*m); r[[idx(i,j) for i in range(n)]] = 1
        A.append(r); lo.append(1); hi.append(1)
    if max_moves is not None and current is not None:   # 현행에서 k칸 이하만 이동
        r = np.zeros(n*m)
        for i in range(n): r[idx(i, current[i])] = 1
        A.append(r); lo.append(n - max_moves); hi.append(n)

    lb = np.zeros(n*m); ub = np.ones(n*m)
    for i, j in (fixed or {}).items():
        lb[idx(i,j)] = 1                                # 고정 요소

    res = milp(c=c, constraints=LinearConstraint(np.array(A), lo, hi),
               integrality=np.ones(n*m), bounds=Bounds(lb, ub))
    if not res.success:
        raise RuntimeError('해를 찾지 못함: ' + str(res.message))
    X = res.x.reshape(n, m)
    sol = {i: int(np.argmax(X[i])) for i in range(n)}
    return sol, float(res.fun)


def solve_qap(C, F, lam=1.0, iters=40000, seed=0):
    """이차 할당 — 인지적으로 가까운 요소(F)는 물리적으로도 가깝게.
       F[i][k] = RGT 평정표에서 구한 요소 i·k의 인지적 유사도. 담금질로 근사."""
    rng = np.random.default_rng(seed)
    D = np.zeros((NPOS, NPOS))
    for a in range(NPOS):
        ra, ca = pos_rc(a)
        for b in range(NPOS):
            rb, cb = pos_rc(b)
            D[a,b] = abs(ra-rb) + abs(ca-cb)
    def obj(perm):
        lin = sum(C[i][perm[i]] for i in range(NELEM))
        quad = sum(F[i][k]*D[perm[i]][perm[k]] for i in range(NELEM) for k in range(i+1,NELEM))
        return lin + lam*quad
    perm = list(rng.permutation(NPOS)); best = perm[:]; bo = obj(perm); co = bo
    for t in range(iters):
        T = max(1e-3, 1.0*(1 - t/iters))
        a, b = rng.integers(0, NELEM, 2)
        if a == b: continue
        p2 = perm[:]; p2[a], p2[b] = p2[b], p2[a]
        o2 = obj(p2)
        if o2 < co or rng.random() < np.exp(-(o2-co)/T):
            perm, co = p2, o2
            if co < bo: best, bo = perm[:], co
    return {i: best[i] for i in range(NELEM)}, bo


# ───────────────────────────────────────────── 6. 출력
def show(sol, title):
    grid = [['·']*COLS for _ in range(ROWS)]
    for i, j in sol.items():
        r, c = pos_rc(j); grid[r-1][c-1] = ELEMS[i]
    print(f'\n  {title}')
    for r in grid: print('   ', ' '.join(f'{x:^9}' for x in r))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=30)
    ap.add_argument('--trials', type=int, default=5)
    ap.add_argument('--csv', default=None, help='실제 데이터 CSV (없으면 합성)')
    ap.add_argument('--qap', action='store_true')
    a = ap.parse_args()

    print('═'*64)
    if a.csv:
        df = load_real(a.csv); TRUE = None
        print(f' 실제 데이터  {a.csv}')
    else:
        df, TRUE = make_synthetic(a.n, a.trials)
        print(f' 합성 데이터  참가자 {a.n}명 × {a.trials}시행 = 관측 {len(df)}개')
    print(f' 발견율 {df.found.mean():.1%}   (미발견 {int((1-df.found).sum())}개는 우측검열)')
    print('═'*64)

    print('\n[1] 발견 확률 모형  ─ 로지스틱 혼합효과')
    mf, fef = fit_found(df)
    if mf is None:
        print('    발견 여부에 변동이 없어 모형을 세우지 않음 — 상수 확률로 대체')
    print(f'    절편 {fef.get("Intercept",0):+.3f}   열 {fef.get("c0",0):+.3f}   행 {fef.get("r0",0):+.3f}')
    print('    → 열·행 계수가 음수면 오른쪽·아랫줄일수록 발견 확률이 낮다는 뜻')

    print('\n[2] 발견 시간 모형  ─ Weibull AFT (우측검열 반영)')
    _, fet = fit_time(df)
    print(f'    절편 {fet["intercept"]:+.3f}   열 {fet["b_col"]:+.3f}   행 {fet["b_row"]:+.3f}')
    if TRUE:
        print(f'    참값                      열 {TRUE["b_col"]:+.3f}   행 {TRUE["b_row"]:+.3f}   ← 복원 확인')
    print(f'    한 칸 오른쪽 = ×{np.exp(fet["b_col"]):.3f}배,  아랫줄 = ×{np.exp(fet["b_row"]):.3f}배')

    print('\n[3] 비용 행렬  c[요소][자리]  (기대 비용, 초)')
    C = cost_matrix(fet, fef)
    print('    자리별 평균:', '  '.join(f'{pos_rc(j)[0]}행{pos_rc(j)[1]}열 {C[:,j].mean():5.2f}' for j in range(0,NPOS,2)), '...')

    print('\n[4] 최적 배치  ─ 가중치 없이')
    cur = {i: i for i in range(NELEM)}                       # 현행 = 요소 i가 자리 i
    s0, v0 = solve_linear(C);                 show(s0, f'제약 없음                  비용 {v0:.2f}')
    s0b, v0b = solve_milp(C, fixed={0:0, 1:1}); show(s0b, f'+ 고정 요소 2개            비용 {v0b:.2f}')
    print(f'\n    비용이 같다 ({v0:.2f} = {v0b:.2f}). 요소 중요도가 없으면 모든 요소가 교환 가능해져')
    print('    어떤 배치든 총합이 똑같다. 최적화할 것이 없는 상태 — 안건 ②가 필요한 이유.')

    print('\n[5] 최적 배치  ─ 요소 중요도 w 를 넣으면')
    W = np.array([1.0, 1.0, .7, .7, .6, .5, .4, .4, .5, 2.0])   # 스킨스캔을 중요 기능으로 가정
    print('    w =', '  '.join(f'{ELEMS[i]} {W[i]:.1f}' for i in (0,2,9)), ' ...')
    Cw = cost_matrix(fet, fef, w=W)
    s1, v1 = solve_linear(Cw);                show(s1, f'제약 없음                  비용 {v1:.2f}')
    s2, v2 = solve_milp(Cw, fixed={0:0, 1:1}); show(s2, f'+ 메이크업·스킨케어 고정    비용 {v2:.2f}')
    s3, v3 = solve_milp(Cw, fixed={0:0, 1:1}, max_moves=3, current=cur)
    show(s3, f'+ 3칸 이하만 이동           비용 {v3:.2f}')
    C = Cw

    if a.qap:
        rng = np.random.default_rng(1)
        F = rng.random((NELEM, NELEM)); F = (F+F.T)/2; np.fill_diagonal(F, 0)   # RGT 유사도 자리표시
        s4, v4 = solve_qap(C, F, lam=0.6)
        show(s4, f'QAP — 인지적 인접 반영     목적값 {v4:.2f}')
        print('\n    ※ F는 지금 난수다. RGT 평정표가 나오면 요소 간 유클리드 거리로 교체할 것.')

    print(f'\n  제약이 늘수록 비용이 오른다 ({v1:.2f} → {v2:.2f} → {v3:.2f}).')
    print('  그 증가분이 "현실 제약을 지키느라 포기한 시간"이고, 발표에서 보여줄 트레이드오프다.')
    print('═'*64)


if __name__ == '__main__':
    main()
