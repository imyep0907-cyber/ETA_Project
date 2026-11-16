"""
ETA 프로젝트 — 올리브영 스킨스캔 인지·이용 설문 시각화
=====================================================

입력 : 설문 원본 xlsx (Google Forms 내보내기, 시트 '설문지 응답 시트1')
출력 : results/ 아래 PNG 5종 + 집계 CSV

사용법
    python survey_viz.py --input data/survey_raw.xlsx --outdir results

설계 메모
    - 색은 마지막에 정했다. 형태(막대/누적막대/소형다중)를 먼저 고르고 색을 붙였다.
    - 단일 계열에는 범례를 두지 않고 제목이 계열을 말한다. 2계열부터 범례 + 직접 라벨.
    - 다중선택 문항(q7, q10)은 쉼표로 이어 붙은 원본을 5개 지표 열로 분해한다.
      자유응답("발견", "몰라요")은 집계에서 제외하고 개수만 보고한다.
    - 분모를 그래프마다 명시한다. 인지자(n=25)와 비인지자(n=98)의 분모가 다르다.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager

# ──────────────────────────────────────────────────────────────────────
# 0. 색 토큰 — 무채색이 기본, 강조할 때만 파랑/빨강
#
#    원칙. 막대는 전부 회색으로 깔고, 그림이 말하려는 한 가지에만 색을 준다.
#    색은 장식이 아니라 "여기를 보라"는 신호이므로 한 그림에 하나만 쓴다.
#
#    검증(validate_palette.js, light): 회색↔파랑 ΔE 20.8(정상)·18.1(protan),
#    회색↔빨강 ΔE 22.3(정상)·16.8(deutan)으로 분리 충분. 회색은 채도 하한에
#    걸리지만 범주 슬롯이 아니라 배경 역할이라 의도한 값이고, 표면 대비
#    경고는 모든 막대에 직접 라벨을 달아 해소한다.
# ──────────────────────────────────────────────────────────────────────
GRAY        = "#a9a79e"   # 기본 막대
GRAY_LIGHT  = "#d0cec5"   # 보조 계열
GRAY_DARK   = "#6e6c66"   # 강조는 하되 색은 쓰고 싶지 않을 때
ACCENT      = "#2a78d6"   # 파랑 — 이 그림의 요점
ACCENT_RED  = "#b03c3b"   # 빨강 — 문제·부정 쪽을 짚을 때

# 발산형: 빨강 ↔ 파랑, 가운데는 회색 (무지개 금지, 중앙에 색상 금지)
DIV_NEG_STRONG = ACCENT_RED
DIV_NEG_LIGHT  = "#d79c9b"
DIV_MID        = "#d8d7d0"
DIV_POS_LIGHT  = "#9dc0e8"
DIV_POS_STRONG = ACCENT

SURFACE   = "#fcfcfb"
INK       = "#0b0b0b"
INK_2     = "#52514e"
INK_MUTED = "#898781"
GRIDLINE  = "#e1e0d9"
BASELINE  = "#c3c2b7"


def setup_style() -> None:
    """한글 폰트와 전역 스타일. 격자·축은 뒤로 물린다."""
    for name in ("Noto Sans CJK KR", "NanumGothic", "Malgun Gothic", "AppleGothic"):
        if any(f.name == name for f in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = name
            break
    plt.rcParams.update({
        "axes.unicode_minus": False,
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "text.color": INK,
        "axes.labelcolor": INK_2,
        "xtick.color": INK_MUTED,
        "ytick.color": INK_MUTED,
        "axes.edgecolor": BASELINE,
        "grid.color": GRIDLINE,
        "grid.linewidth": 0.8,
        "axes.titlesize": 14,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.titlepad": 34,
        "font.size": 10.5,
    })


def strip_chrome(ax, *, keep: str = "bottom") -> None:
    """축 테두리를 기준선 하나만 남긴다."""
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(side == keep)
    if keep in ("bottom", "left"):
        ax.spines[keep].set_color(BASELINE)
        ax.spines[keep].set_linewidth(1.0)


# ──────────────────────────────────────────────────────────────────────
# 1. 적재와 정리
# ──────────────────────────────────────────────────────────────────────
COLS = [
    "ts",               # 타임스탬프
    "q1_freq",          # 올리브영 앱 이용 빈도
    "q2_aware",         # 스킨스캔 인지 여부  ← 분기점
    "q3_used",          # (인지자) 이용 경험
    "q4_bought",        # (이용자) 추천 제품 확인·구매
    "q5_helpful",       # (확인자) 도움 정도 1~5
    "q6_knowloc",       # (인지자) 위치를 아는가
    "q7_loc_aware",     # (인지자) 위치 인식 — 다중선택
    "q8_visible",       # (인지자) 노출도 1~5
    "q9_free",          # (인지자) 자유응답
    "q10_loc_unaware",  # (비인지자) 있을 법한 위치 — 다중선택
    "q11_intent_use",   # (비인지자) 이용 의향 1~5
    "q12_intent_buy",   # (비인지자) 구매 의향 1~5
    "q13_age",
    "q14_sex",
]

LOCATIONS = [
    "앱 메인(홈)",
    "검색창",
    "카테고리 탭",
    "올영매장 탭",
    "마이 탭",
]

# 원본 응답 문자열 → 표준 위치명. 부분일치로 잡는다.
LOC_PATTERNS = {
    "앱 메인(홈)":  r"메인|홈",
    "검색창":       r"검색",
    "카테고리 탭":  r"카테고리",
    "올영매장 탭":  r"올영매장|매장",
    "마이 탭":      r"마이",
}

AWARE_YES = "예, 알고 있었다"

# 원본 보기글이 길어서 축 라벨용 짧은 이름으로 접는다. 순서는 빈도 오름차순.
#
# 주의. 원래 5개 보기지만 상위 세 칸의 n이 10/9/2로 너무 작아서, 비율이
# 한두 명에 요동친다(주 2~3회는 9명 중 6명이라 66.7%가 나온다). 그래서 집단
# 비교 그림에서는 '주 1회 이상' 하나로 묶는다. 5단계 원자료는 CSV에 남긴다.
FREQ_PATTERNS: list[tuple[str, str]] = [
    (r"거의 이용하지 않", "거의 안 씀"),
    (r"월 ?1", "월 1~2회"),
    (r"주 ?1", "주 1회"),
    (r"주 ?2", "주 2~3회"),
    (r"거의 매일", "거의 매일"),
]

FREQ_COLLAPSE = {
    "거의 안 씀": "거의 안 씀",
    "월 1~2회": "월 1~2회",
    "주 1회": "주 1회 이상",
    "주 2~3회": "주 1회 이상",
    "거의 매일": "주 1회 이상",
}
FREQ_COLLAPSE_ORDER = ["거의 안 씀", "월 1~2회", "주 1회 이상"]


def fold_freq(value) -> str | float:
    if pd.isna(value):
        return np.nan
    text = str(value)
    for pat, short in FREQ_PATTERNS:
        if re.search(pat, text):
            return short
    return "기타"


def load(path: Path) -> pd.DataFrame:
    df = pd.read_excel(path, sheet_name=0)
    if df.shape[1] != len(COLS):
        raise ValueError(
            f"열 개수가 {df.shape[1]}개다. {len(COLS)}개를 기대했다. "
            "설문 문항이 바뀌었다면 COLS를 고칠 것."
        )
    df.columns = COLS
    df["aware"] = df["q2_aware"].astype(str).str.strip().eq(AWARE_YES)
    df["freq"] = df["q1_freq"].map(fold_freq)
    df["freq3"] = df["freq"].map(FREQ_COLLAPSE)
    return df


def split_multi(series: pd.Series) -> tuple[pd.DataFrame, list[str]]:
    """쉼표로 이어 붙은 다중선택을 5개 불리언 열로 분해한다.

    반환: (지표 DataFrame, 어느 위치에도 매칭되지 않은 원본 응답 목록)
    """
    out = pd.DataFrame(False, index=series.index, columns=LOCATIONS)
    unmatched: list[str] = []
    for idx, raw in series.items():
        if pd.isna(raw):
            continue
        text = str(raw)
        hit = False
        for loc, pat in LOC_PATTERNS.items():
            if re.search(pat, text):
                out.at[idx, loc] = True
                hit = True
        if not hit:
            unmatched.append(text)
    return out, unmatched


# ──────────────────────────────────────────────────────────────────────
# 2. 그림 1 — 인지 퍼널
#    형태: 가로 막대 (단계가 줄어드는 단일 계열, 라벨이 길다 → 가로)
# ──────────────────────────────────────────────────────────────────────
def fig_funnel(df: pd.DataFrame, outdir: Path) -> pd.DataFrame:
    n_total = len(df)
    n_aware = int(df["aware"].sum())
    n_used = int(df["q3_used"].astype(str).str.contains("매장|모바일", na=False).sum())
    n_checked = int(df["q5_helpful"].notna().sum())
    n_bought = int(
        df["q4_bought"].astype(str).str.contains("구매했다|구매함", na=False).sum()
    )

    stages = ["전체 응답", "스킨스캔 인지", "이용 경험 있음", "추천 제품 확인", "실제 구매"]
    values = [n_total, n_aware, n_used, n_checked, n_bought]

    fig, ax = plt.subplots(figsize=(8.6, 4.2))
    y = np.arange(len(stages))[::-1]
    ax.barh(y, values, height=0.58, color=GRAY, zorder=3)

    for yi, v in zip(y, values):
        pct = v / n_total * 100
        ax.text(v + n_total * 0.012, yi,
                f"{v}명" + (f"  ({pct:.1f}%)" if v else "  (0%)"),
                va="center", ha="left", fontsize=10.5,
                color=INK_2 if v else ACCENT_RED,
                fontweight="normal" if v else "bold")

    ax.set_yticks(y, stages, fontsize=10.5, color=INK)
    ax.set_xlim(0, n_total * 1.22)
    ax.set_xticks([])
    ax.xaxis.grid(False)
    strip_chrome(ax, keep="left")
    ax.set_title("인지에서 구매까지 — 단계마다 사람이 빠진다", color=INK)
    ax.text(0, 1.015, f"전체 응답 {n_total}명 기준 · 마지막 단계 구매자 0명",
            transform=ax.transAxes, fontsize=9.5, color=INK_MUTED, va="bottom")
    fig.tight_layout()
    fig.savefig(outdir / "01_funnel.png", dpi=200)
    plt.close(fig)

    return pd.DataFrame({"단계": stages, "인원": values,
                         "전체대비(%)": [round(v / n_total * 100, 1) for v in values]})


# ──────────────────────────────────────────────────────────────────────
# 3. 그림 2 — 위치 인식: 인지자 vs 비인지자  ★ 핵심 그림
#    형태: 묶음 가로 막대 (2계열 → 범례 + 직접 라벨)
# ──────────────────────────────────────────────────────────────────────
def fig_location(df: pd.DataFrame, outdir: Path) -> tuple[pd.DataFrame, dict]:
    aware = df[df["aware"]]
    unaware = df[~df["aware"]]

    m_aware, un_a = split_multi(aware["q7_loc_aware"])
    m_unaware, un_u = split_multi(unaware["q10_loc_unaware"])

    n_a, n_u = len(aware), len(unaware)
    pct_a = m_aware.sum() / n_a * 100
    pct_u = m_unaware.sum() / n_u * 100

    order = pct_u.sort_values(ascending=True).index.tolist()
    pa = pct_a[order].values
    pu = pct_u[order].values

    fig, ax = plt.subplots(figsize=(9.2, 4.8))
    y = np.arange(len(order))
    h = 0.36
    gap = 0.02  # 인접 막대 사이 2px 상당의 표면 간격

    # 인지자(경험한 위치)만 색을 주고, 비인지자(기대 위치)는 회색 배경으로 둔다
    ax.barh(y + (h + gap) / 2, pa, height=h, color=ACCENT,
            label=f"인지자 — 경험한 위치 (n={n_a})", zorder=3)
    ax.barh(y - (h + gap) / 2, pu, height=h, color=GRAY,
            label=f"비인지자 — 기대 위치 (n={n_u})", zorder=3)

    for yi, v in zip(y + (h + gap) / 2, pa):
        ax.text(v + 1.2, yi, f"{v:.0f}%", va="center", ha="left",
                fontsize=10, color=INK_2)
    for yi, v in zip(y - (h + gap) / 2, pu):
        ax.text(v + 1.2, yi, f"{v:.0f}%", va="center", ha="left",
                fontsize=10, color=INK_2)

    ax.set_yticks(y, order, fontsize=10.5, color=INK)
    ax.set_xlim(0, max(pa.max(), pu.max()) * 1.26)
    ax.set_xticks([])
    strip_chrome(ax, keep="left")
    ax.legend(loc="lower right", frameon=False, fontsize=9.5, labelcolor=INK_2)
    ax.set_title("실제 위치를 아는 사람만 '올영매장 탭'을 지목한다", color=INK)
    ax.text(0, 1.015,
            "실제 위치는 '올영매장 탭' · 복수 응답",
            transform=ax.transAxes, fontsize=9.5, color=INK_MUTED, va="bottom")
    fig.tight_layout()
    fig.savefig(outdir / "02_location.png", dpi=200)
    plt.close(fig)

    table = pd.DataFrame({
        "위치": order,
        f"인지자(%) n={n_a}": np.round(pa, 1),
        f"비인지자(%) n={n_u}": np.round(pu, 1),
    })
    return table, {"인지자_미분류": un_a, "비인지자_미분류": un_u}


# ──────────────────────────────────────────────────────────────────────
# 4. 그림 3 — 노출도 분포
#    형태: 세로 막대 (1~5점의 자연 순서 → 가로축이 점수)
# ──────────────────────────────────────────────────────────────────────
def fig_visibility(df: pd.DataFrame, outdir: Path) -> pd.DataFrame:
    s = df.loc[df["aware"], "q8_visible"].dropna().astype(int)
    counts = s.value_counts().reindex(range(1, 6), fill_value=0)
    n, mean = len(s), s.mean()

    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    ax.bar(counts.index, counts.values, width=0.6, color=GRAY, zorder=3)
    for x, v in zip(counts.index, counts.values):
        if v:
            ax.text(x, v + n * 0.02, f"{v}명", ha="center", va="bottom",
                    fontsize=10.5, color=INK_2)

    ax.axvline(mean, color=ACCENT_RED, lw=1.5, ls=(0, (4, 3)), zorder=4)
    ax.text(mean + 0.09, counts.max() * 0.95, f"평균 {mean:.2f}",
            fontsize=10, color=ACCENT_RED, ha="left", fontweight="bold")

    ax.set_xticks(range(1, 6),
                  ["1\n전혀\n눈에 안 띔", "2", "3", "4", "5\n매우\n잘 보임"],
                  fontsize=9.5, color=INK_2)
    ax.set_ylim(0, counts.max() * 1.22)
    ax.set_yticks([])
    ax.yaxis.grid(False)
    strip_chrome(ax, keep="bottom")
    ax.set_title("아는 사람조차 '눈에 띄지 않는다'고 답했다", color=INK)
    ax.text(0, 1.015, f"스킨스캔 인지자 {n}명 · 1~5점 척도",
            transform=ax.transAxes, fontsize=9.5, color=INK_MUTED, va="bottom")
    fig.tight_layout()
    fig.savefig(outdir / "03_visibility.png", dpi=200)
    plt.close(fig)

    return pd.DataFrame({"점수": counts.index, "응답 수": counts.values})


# ──────────────────────────────────────────────────────────────────────
# 5. 그림 4 — 집단별 인지율 (소형 다중)
#    형태: 두 패널 세로 막대 + 공통 기준선 (이중축 금지)
# ──────────────────────────────────────────────────────────────────────
def fig_awareness_by_group(df: pd.DataFrame, outdir: Path) -> pd.DataFrame:
    overall = df["aware"].mean() * 100

    order = [s for s in FREQ_COLLAPSE_ORDER if s in set(df["freq3"])]
    freq = df.groupby("freq3")["aware"].agg(["mean", "size"]).reindex(order)
    sex = df.groupby("q14_sex")["aware"].agg(["mean", "size"])

    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.0),
                             gridspec_kw={"width_ratios": [1.6, 1]})

    for ax, (data, title) in zip(
        axes,
        [(freq, "앱을 자주 쓸수록 더 알고 있다"), (sex, "성별")],
    ):
        pct = data["mean"].values * 100
        x = np.arange(len(data))
        ax.bar(x, pct, width=0.55, color=GRAY, zorder=3)
        for xi, v, nn in zip(x, pct, data["size"].values):
            ax.text(xi, v + 1.4, f"{v:.1f}%", ha="center", va="bottom",
                    fontsize=10.5,
                    color=INK if v > overall else INK_MUTED,
                    fontweight="bold" if v > overall else "normal")
            ax.text(xi, 1.4, f"n={nn}", ha="center", va="bottom",
                    fontsize=9, color="#ffffff" if v > 8 else INK_MUTED)
        # 색은 기준선 하나에만 — 넘는 집단은 라벨 굵기로 구분한다
        ax.axhline(overall, color=ACCENT_RED, lw=1.3, ls=(0, (4, 3)), zorder=4)
        ax.set_xticks(x, [str(i) for i in data.index], fontsize=9.5, color=INK)
        ax.set_ylim(0, 40)
        ax.set_yticks([])
        ax.yaxis.grid(False)
        strip_chrome(ax, keep="bottom")
        ax.set_title(title, color=INK, fontsize=11.5, pad=8)

    axes[1].text(len(sex) - 0.42, overall + 0.9, f"전체 {overall:.1f}%",
                 fontsize=9.5, color=ACCENT_RED, ha="right", va="bottom")
    fig.suptitle("누가 스킨스캔을 알고 있나", x=0.012, y=0.975, ha="left",
                 fontsize=14, fontweight="bold", color=INK)
    fig.text(0.012, 0.905, f"전체 {len(df)}명 · 점선은 전체 인지율 {overall:.1f}%",
             fontsize=9.5, color=INK_MUTED, ha="left", va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.86))
    fig.savefig(outdir / "04_awareness_by_group.png", dpi=200)
    plt.close(fig)

    # CSV에는 묶기 전 5단계도 함께 남긴다
    freq5 = (df.groupby("freq")["aware"].agg(["mean", "size"])
               .reindex([s for _, s in FREQ_PATTERNS if s in set(df["freq"])]))

    out = pd.concat([
        freq5.assign(구분="이용 빈도(5단계)").reset_index().rename(columns={"freq": "집단"}),
        freq.assign(구분="이용 빈도(묶음)").reset_index().rename(columns={"freq3": "집단"}),
        sex.assign(구분="성별").reset_index().rename(columns={"q14_sex": "집단"}),
    ])
    out["인지율(%)"] = (out["mean"] * 100).round(1)
    return out[["구분", "집단", "size", "인지율(%)"]].rename(columns={"size": "n"})


# ──────────────────────────────────────────────────────────────────────
# 6. 그림 5 — 소개 후 의향 (발산형 누적 막대)
#    형태: 1~2 부정 / 3 중립 회색 / 4~5 긍정. 중립을 기준선에 걸친다.
# ──────────────────────────────────────────────────────────────────────
def fig_intent(df: pd.DataFrame, outdir: Path) -> pd.DataFrame:
    unaware = df[~df["aware"]]
    items = [("이용 의향", "q11_intent_use"), ("구매 의향", "q12_intent_buy")]

    rows = []
    for label, col in items:
        s = unaware[col].dropna().astype(int)
        c = s.value_counts().reindex(range(1, 6), fill_value=0)
        rows.append({"항목": label, "n": len(s), "평균": round(s.mean(), 2),
                     **{f"{k}점": int(v) for k, v in c.items()}})
    tab = pd.DataFrame(rows)

    fig, ax = plt.subplots(figsize=(9.4, 3.6))
    colors = [DIV_NEG_STRONG, DIV_NEG_LIGHT, DIV_MID, DIV_POS_LIGHT, DIV_POS_STRONG]
    names = ["1 전혀 없다", "2", "3 보통", "4", "5 매우 있다"]
    span_left, span_right = 0.0, 0.0

    for i, r in tab.iterrows():
        n = r["n"]
        pcts = [r[f"{k}점"] / n * 100 for k in range(1, 6)]
        # 중립(3점)의 절반이 0에 오도록 왼쪽 오프셋을 잡는다
        left = -(pcts[0] + pcts[1] + pcts[2] / 2)
        span_left = min(span_left, left)
        for p, col, nm in zip(pcts, colors, names):
            ax.barh(i, p, left=left, height=0.46, color=col, zorder=3,
                    edgecolor=SURFACE, linewidth=1.6,
                    label=nm if i == 0 else None)
            if p >= 6:
                ax.text(left + p / 2, i, f"{p:.0f}", ha="center", va="center",
                        fontsize=9.5,
                        color="#ffffff" if col in (DIV_NEG_STRONG, DIV_POS_STRONG) else INK_2)
            left += p
        span_right = max(span_right, left)

    ax.axvline(0, color=BASELINE, lw=1.2, zorder=4)
    ax.set_yticks(range(len(tab)),
                  [f"{r['항목']}\n평균 {r['평균']}" for _, r in tab.iterrows()],
                  fontsize=10.5, color=INK)
    ax.set_xticks([])
    pad = (span_right - span_left) * 0.04
    ax.set_xlim(span_left - pad, span_right + pad)
    ax.set_ylim(len(tab) - 0.55, -0.55)
    strip_chrome(ax, keep="left")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.04), ncol=5,
              frameon=False, fontsize=9.5, labelcolor=INK_2, handlelength=1.1)
    ax.set_title("설명을 듣고 나면 쓰겠다는 사람이 다수다", color=INK)
    ax.text(0, 1.015, f"스킨스캔 비인지자 {tab['n'].iloc[0]}명 · 단위 % · 세로선은 '보통'의 중앙",
            transform=ax.transAxes, fontsize=9.5, color=INK_MUTED, va="bottom")
    fig.tight_layout()
    fig.savefig(outdir / "05_intent.png", dpi=200)
    plt.close(fig)

    return tab


# ──────────────────────────────────────────────────────────────────────
# 7. 실행
# ──────────────────────────────────────────────────────────────────────
def main() -> None:
    ap = argparse.ArgumentParser(description="ETA 설문 시각화")
    ap.add_argument("--input", required=True, type=Path, help="설문 원본 xlsx")
    ap.add_argument("--outdir", default=Path("results"), type=Path)
    args = ap.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    setup_style()
    df = load(args.input)

    print(f"[적재] 전체 {len(df)}명 · 인지자 {int(df['aware'].sum())}명 "
          f"· 비인지자 {int((~df['aware']).sum())}명")

    t1 = fig_funnel(df, args.outdir)
    t2, unmatched = fig_location(df, args.outdir)
    t3 = fig_visibility(df, args.outdir)
    t4 = fig_awareness_by_group(df, args.outdir)
    t5 = fig_intent(df, args.outdir)

    for name, t in [("01_funnel", t1), ("02_location", t2), ("03_visibility", t3),
                    ("04_awareness_by_group", t4), ("05_intent", t5)]:
        t.to_csv(args.outdir / f"{name}.csv", index=False, encoding="utf-8-sig")

    for key, vals in unmatched.items():
        if vals:
            print(f"[확인 필요] {key} — 위치로 분류되지 않은 자유응답 {len(vals)}건: {vals}")

    print(f"[완료] PNG 5종 + CSV 5종 → {args.outdir.resolve()}")


if __name__ == "__main__":
    main()
