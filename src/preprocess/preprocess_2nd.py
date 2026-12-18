#!/usr/bin/env python3
"""ETA 2차 TSV 전처리  —  TSV 폴더를 주면 quality.csv · fixations.csv 를 만든다.

    python preprocess.py ./tsv ./out

TSV 는 'TAVE 6_Data_Export.tsv' 처럼 이름에 TAVE 번호가 들어 있어야 한다.
재추출본이 오면 같은 명령을 다시 돌리면 된다 — 좌표가 생긴 파일만 fixations 에 추가된다.
"""
import sys, re, glob, os
import pandas as pd, numpy as np

# 현장 기록 PDF  TAVE: (실험자, 두번째조건, A초, A찾음, X초, X찾음)
REC = {6:(1,'C',120,0,34,1), 7:(2,'B',120,0,120,1), 8:(3,'B',43,1,78,1), 9:(4,'C',104,0,24,1),
      10:(5,'B',17,1,49,1), 11:(6,'C',41,1,68,1), 12:(7,'B',20,1,20,1), 13:(8,'C',52,1,10,1),
      14:(9,'B',20,1,85,0), 15:(10,'C',113,1,17,1)}
MIN_VALID = 0.70          # 제외 기준 — 바꾸려면 여기만

def num(s):               # Tobii 는 소수점을 쉼표로 쓰는 열이 있다
    return pd.to_numeric(s.astype(str).str.replace(',', '.', regex=False), errors='coerce')

def run(src, dst):
    os.makedirs(dst, exist_ok=True)
    qual, fx = [], []
    for p in sorted(glob.glob(os.path.join(src, '*.tsv'))):
        m = re.search(r'TAVE\s*(\d+)', os.path.basename(p))
        if not m or int(m.group(1)) not in REC:
            print(f'건너뜀: {os.path.basename(p)}'); continue
        t = int(m.group(1))
        d = pd.read_csv(p, sep='\t', encoding='utf-8-sig', low_memory=False)
        d.columns = [c.strip() for c in d.columns]          # 열 이름에 공백이 붙어 온다
        full = 'FixationPointX (MCSpx)' in d.columns
        sid, arm, At, Ae, Xt, Xe = REC[t]
        # Rec 01 = A조건,  Rec 02 = 두 번째 조건
        for i, rec in enumerate(sorted(d['RecordingName'].dropna().unique())):
            g = d[d['RecordingName'] == rec]
            ts = num(g['RecordingTimestamp']); t0 = ts.min()
            cond = 'A' if i == 0 else arm
            stop = At if cond == 'A' else Xt
            found = Ae if cond == 'A' else Xe
            valid = np.nan
            if full:
                # ★ 한쪽 눈이라도 유효하면 유효.  둘 다로 잡으면 멀쩡한 참가자가 잘린다
                valid = round(float(((num(g['ValidityLeft']) <= 2) | (num(g['ValidityRight']) <= 2)).mean()), 3)
                f = g[g['GazeEventType'] == 'Fixation'].copy(); f['fi'] = num(f['FixationIndex'])
                ff = f.groupby('fi').agg(
                    t_ms=('RecordingTimestamp', lambda s: num(s).min()),
                    dur_ms=('GazeEventDuration', lambda s: num(s).iloc[0]),
                    x_mcs=('FixationPointX (MCSpx)', lambda s: num(s).mean()),
                    y_mcs=('FixationPointY (MCSpx)', lambda s: num(s).mean()),
                    x_mm=('StrictAverageGazePointX (ADCSmm)', lambda s: num(s).mean()),
                    y_mm=('StrictAverageGazePointY (ADCSmm)', lambda s: num(s).mean()),
                ).dropna(subset=['x_mcs']).reset_index()
                ff.insert(0, 'cond', cond); ff.insert(0, 'sid', sid); ff.insert(0, 'tave', t)
                ff['t_rel_ms'] = ff['t_ms'] - t0
                fx.append(ff)
            qual.append(dict(tave=t, 실험자=sid, 녹화=rec, 조건=cond, 행수=len(g),
                             녹화길이_s=round(float((ts.max()-t0)/1000), 1), 스톱워치_s=stop,
                             추정t0_s=round(float((ts.max()-t0)/1000 - stop), 1), 찾음=found,
                             유효율=valid, 고시점표본수=int((g['GazeEventType']=='Fixation').sum()),
                             좌표있음=full))
    Q = pd.DataFrame(qual).sort_values(['tave', '녹화'])
    Q['제외대상'] = Q.유효율.notna() & (Q.유효율 < MIN_VALID)
    F = pd.concat(fx, ignore_index=True) if fx else pd.DataFrame()
    Q.to_csv(os.path.join(dst, 'quality.csv'), index=False, encoding='utf-8-sig')
    F.to_csv(os.path.join(dst, 'fixations.csv'), index=False, encoding='utf-8-sig')
    print(Q.to_string(index=False))
    print(f'\n녹화 {len(Q)}개 · 좌표 있는 녹화 {int(Q.좌표있음.sum())}개 · 고시점 {len(F)}개')
    if Q.제외대상.any():
        print(f'유효율 {MIN_VALID:.0%} 미만:', Q[Q.제외대상][["tave","조건","유효율"]].to_dict("records"))

if __name__ == '__main__':
    run(sys.argv[1] if len(sys.argv) > 1 else '.', sys.argv[2] if len(sys.argv) > 2 else './out')
