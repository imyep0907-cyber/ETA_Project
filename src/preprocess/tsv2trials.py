"""
tsv2trials.py — Tobii TSV 익스포트 → 모델링용 정형 CSV
E-T-A / 2026.12

Tobii Studio 에서 "Data Export" 로 뽑은 TSV(86열)를 받아서
① 품질표   quality.csv    참가자별 유효율·거리·고시점 수   → 제외 판정 근거
② 고시점표 fixations.csv  고시점 하나가 한 행              → 탐색 과정 모형
③ 시행표   trials.csv     시행 하나가 한 행 (TTFF·발견여부) → pipeline.py 입력

③ 은 AOI 정의가 있어야 나온다. 1차 데이터는 AOI가 없으므로 ①②만 나온다.

  python tsv2trials.py ./                      1차: 품질표 + 고시점표
  python tsv2trials.py ./ --aoi aoi.json       2차: 시행표까지
  python tsv2trials.py ./ --make-aoi aoi.json  AOI 템플릿 생성 (좌표만 채우면 됨)

trials.csv 의 열 이름은 pipeline.py 가 그대로 읽도록 맞춰 뒀다:
  pid, elem, pos, row, col, found, T_obs
"""
import argparse, json, sys
from pathlib import Path
import numpy as np
import pandas as pd

LIMIT_DEFAULT = 12.0        # 시행 제한시간(초). 미발견은 이 값에서 우측검열
MIN_VALID     = 0.30        # 유효율 이 아래면 제외 (P5 = 0.09 → 탈락)

# TSV에서 실제로 쓰는 열만 읽는다. 86열 전부 읽으면 느리고 메모리만 먹는다.
USE = ['ParticipantName','RecordingTimestamp','MediaName',
       'FixationIndex','GazeEventType','GazeEventDuration',
       'FixationPointX (MCSpx)','FixationPointY (MCSpx)',
       'ValidityLeft','ValidityRight','DistanceLeft','DistanceRight',
       'StudioEvent','StudioEventData','SaccadicAmplitude']


# ───────────────────────────────────────────────── 읽기
def load(path):
    """TSV 한 개를 읽는다. Tobii는 BOM + 탭 + 소수점 쉼표(로케일)를 섞어 내보낸다."""
    df = pd.read_csv(path, sep='\t', encoding='utf-8-sig', low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    have = [c for c in USE if c in df.columns]
    miss = [c for c in USE if c not in df.columns]
    if miss:
        print(f'  ! {path.name}: 없는 열 {miss}', file=sys.stderr)
    df = df[have].copy()
    # 쉼표 소수점이 섞여 들어오면 숫자열이 문자로 읽힌다 → 되돌린다
    for c in df.columns:
        if df[c].dtype == object and c not in ('ParticipantName','MediaName',
                                               'GazeEventType','StudioEvent','StudioEventData'):
            df[c] = pd.to_numeric(df[c].astype(str).str.replace(',', '.', regex=False),
                                  errors='coerce')
    df['pid'] = path.stem
    return df


# ───────────────────────────────────────────────── ① 품질표
def quality(df):
    """유효율 = 양쪽 눈 중 하나라도 유효한 샘플의 비율.
       Tobii의 Validity는 0이 가장 좋고 4가 '못 봄'. 0~2를 유효로 본다."""
    vl = df.get('ValidityLeft'); vr = df.get('ValidityRight')
    ok = ((vl <= 2) | (vr <= 2)) if vl is not None else pd.Series(True, index=df.index)
    fix = df[df.GazeEventType == 'Fixation'].drop_duplicates('FixationIndex')
    dist = pd.concat([df.get('DistanceLeft'), df.get('DistanceRight')]).dropna()
    dur = (df.RecordingTimestamp.max() - df.RecordingTimestamp.min()) / 1000
    return dict(pid=df.pid.iloc[0], rows=len(df), sec=round(dur, 1),
                hz=round(len(df) / dur, 1) if dur else np.nan,
                valid=round(ok.mean(), 3),
                n_fix=len(fix),
                fix_ms=round(fix.GazeEventDuration.median(), 1) if len(fix) else np.nan,
                dist_mm=round(dist.median(), 0) if len(dist) else np.nan,
                use=bool(ok.mean() >= MIN_VALID))


# ───────────────────────────────────────────────── ② 고시점표
def fixations(df):
    """고시점 하나가 한 행. 같은 FixationIndex의 여러 샘플을 하나로 접는다."""
    f = df[df.GazeEventType == 'Fixation'].copy()
    if not len(f): return pd.DataFrame()
    g = f.groupby('FixationIndex', as_index=False).agg(
            pid=('pid', 'first'),
            media=('MediaName', 'first'),
            t_ms=('RecordingTimestamp', 'first'),
            dur=('GazeEventDuration', 'first'),
            x=('FixationPointX (MCSpx)', 'mean'),
            y=('FixationPointY (MCSpx)', 'mean'))
    g = g.sort_values('t_ms').reset_index(drop=True)
    g['idx']  = np.arange(1, len(g) + 1)
    g['prog'] = g.idx / len(g)                                   # 세션 내 진행도 0~1
    g['amp']    = np.hypot(g.x.diff(), g.y.diff())               # 직전 고시점에서의 도약 거리
    g['spread'] = np.hypot(g.x.rolling(5).std(), g.y.rolling(5).std())  # 최근 5개의 탐색 퍼짐
    return g


# ───────────────────────────────────────────────── ③ 시행표
def make_aoi_template(path, media):
    """조건별 AOI 템플릿. 좌표는 조건 이미지에서 재서 채운다.
       rect = [x, y, w, h] (MCSpx, 왼쪽 위 기준)"""
    spec = dict(
        limit=LIMIT_DEFAULT,
        target='스킨스캔',
        note='rect는 [x, y, w, h], MCSpx 기준. col/row는 그 조건에서 타깃이 놓인 격자 위치.',
        conditions={m: dict(col=0, row=0, rect=[0, 0, 101, 238]) for m in sorted(media)})
    Path(path).write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'AOI 템플릿 → {path}   조건 {len(media)}개. col/row/rect 채워서 --aoi 로 다시 돌려.')


def trials(fx, df, spec):
    """TTFF = (타깃 AOI에 처음 들어간 고시점의 시각) − (그 조건이 뜬 시각)

       t0는 세 곳에서 온다. 있는 것부터 쓴다:
         ① StudioEvent 의 ImageStart/MovieStart   ← Tobii가 자극을 띄운 경우
         ② MediaName 이 바뀌는 첫 행              ← 미디어 단위로 나뉜 경우
         ③ 그 미디어의 첫 샘플                    ← 최후수단
       웹앱이 onset을 밀리초로 남기면 그걸 쓰는 게 제일 정확하다 (--onset)."""
    limit = spec.get('limit', LIMIT_DEFAULT)
    conds = spec['conditions']
    out = []

    ev = df[df.StudioEvent.astype(str).str.contains('Start', na=False)] \
         if 'StudioEvent' in df else df.iloc[0:0]

    for media, c in conds.items():
        m = fx[fx.media == media]
        if not len(m): continue

        e = ev[ev.StudioEventData.astype(str) == str(media)]
        if len(e):                                   # ①
            t0 = float(e.RecordingTimestamp.iloc[0])
        else:                                        # ②③
            t0 = float(m.t_ms.min())

        x, y, w, h = c['rect']
        inside = m[(m.x >= x) & (m.x <= x + w) & (m.y >= y) & (m.y <= y + h)]
        hit = inside[inside.t_ms >= t0]

        if len(hit):
            T, found = (float(hit.t_ms.iloc[0]) - t0) / 1000, 1
            if T > limit: T, found = limit, 0        # 제한시간 넘으면 미발견 처리
        else:
            T, found = limit, 0

        out.append(dict(pid=fx.pid.iloc[0], elem=spec.get('target', 'target'),
                        cond=media, pos=f"r{c['row']}c{c['col']}",
                        row=c['row'], col=c['col'],
                        found=found, T_obs=round(T, 3),
                        n_fix=len(m), n_in=len(inside)))
    return pd.DataFrame(out)


# ───────────────────────────────────────────────── 실행
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('folder', help='TSV 익스포트가 들어 있는 폴더')
    ap.add_argument('--aoi', help='AOI 정의 JSON — 있으면 trials.csv까지 만든다')
    ap.add_argument('--make-aoi', help='AOI 템플릿을 이 경로에 만들고 끝낸다')
    ap.add_argument('--out', default='.', help='결과를 쓸 폴더')
    ap.add_argument('--keep-all', action='store_true', help='유효율 낮은 참가자도 포함')
    a = ap.parse_args()

    files = sorted(Path(a.folder).glob('*.tsv'))
    if not files: sys.exit(f'{a.folder} 에 .tsv 가 없다')
    outdir = Path(a.out); outdir.mkdir(parents=True, exist_ok=True)

    print('═' * 62)
    qs, fxs, raw = [], [], {}
    for p in files:
        df = load(p); raw[p.stem] = df
        q = quality(df); qs.append(q)
        f = fixations(df)
        if len(f): fxs.append(f)
        mark = '' if q['use'] else '   ← 제외'
        print(f"  {q['pid']:<4} {q['rows']:>6,}행 {q['sec']:>6.1f}s  "
              f"고시점 {q['n_fix']:>4}  중앙 {q['fix_ms']:>5.0f}ms  "
              f"유효 {q['valid']:>5.1%}  {q['dist_mm']:>4.0f}mm{mark}")

    Q = pd.DataFrame(qs); Q.to_csv(outdir / 'quality.csv', index=False)
    use = set(Q.pid) if a.keep_all else set(Q[Q.use].pid)

    F = pd.concat(fxs, ignore_index=True) if fxs else pd.DataFrame()
    if len(F):
        F = F[F.pid.isin(use)]
        F.to_csv(outdir / 'fixations.csv', index=False)

    print('─' * 62)
    print(f"  quality.csv     참가자 {len(Q)}명  (사용 {len(use)}명)")
    print(f"  fixations.csv   고시점 {len(F):,}개")

    if a.make_aoi:
        media = {m for d in raw.values() for m in d.MediaName.dropna().unique()}
        make_aoi_template(a.make_aoi, media)
        return

    if not a.aoi:
        print('\n  AOI 정의가 없어서 trials.csv 는 못 만든다.')
        print('  --make-aoi aoi.json 으로 템플릿을 뽑고, 좌표를 채워서 --aoi 로 다시 돌려.')
        print('═' * 62)
        return

    spec = json.loads(Path(a.aoi).read_text(encoding='utf-8'))
    ts = [trials(F[F.pid == pid], raw[pid], spec) for pid in sorted(use) if len(F[F.pid == pid])]
    T = pd.concat([t for t in ts if len(t)], ignore_index=True) if ts else pd.DataFrame()
    if not len(T):
        print('\n  시행이 하나도 안 잡혔다. aoi.json 의 조건 이름이 MediaName 과 같은지 확인해.')
        return
    T.to_csv(outdir / 'trials.csv', index=False)
    print(f"  trials.csv      시행 {len(T)}개   발견율 {T.found.mean():.1%}")
    print(f"\n  → python pipeline.py --data {outdir/'trials.csv'}")
    print('═' * 62)


if __name__ == '__main__':
    main()
