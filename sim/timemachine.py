"""TSLA 개장 범위 돌파 매매 — 남은 장 1만 번 시뮬레이션 (타임머신)

설정 (2026-10-19, 월)
- 개장 15분 범위: 354.47 ~ 362.18
- 진입: 10:15, 범위 위 첫 5분봉 종가 364.18
- 손절: 358.32 (범위 가운데) / 목표: 370.04 (위험 5.86의 1배)
- 시간 청산: 15:55 (15:50 봉 종가)

방법
- 10:15~15:50에 시작하는 5분봉 68개 각각을, 다른 날 '같은 시간대' 봉 하나로 무작위 대체
  (부트스트랩: 기존 데이터에서 복원추출로 뽑아 가상의 길을 만드는 방법)
- 각 봉의 종가·고가·저가는 직전 봉 종가 대비 변화율로 저장돼 있음
- 한 봉 안에서 손절가와 목표가를 둘 다 건드리면 손절로 처리(보수적 가정)
"""
import math
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parent.parent / "data" / "tsla_5m_slots.txt"
TRADE_DAY = "2026-10-19"
ENTRY, STOP, TARGET = 364.18, 358.32, 370.04
RISK = ENTRY - STOP
N_SIMS, SEED = 10_000, 19


def load():
    days = {}
    for line in DATA.read_text().splitlines():
        if not line.startswith("2026"):
            continue
        date, *bars = line.split()
        days[date] = np.array([[int(x) for x in b.split(",")] for b in bars], dtype=float) / 1e4
    return days


def run_path(bars):
    """bars: (68, 3) 로그수익률 [종가, 고가, 저가]. 결과: (청산 사유, 청산가, 청산 봉 번호)"""
    prev = ENTRY
    for k, (rc, rh, rl) in enumerate(bars):
        if prev * math.exp(rl) <= STOP:
            return "손절", STOP, k
        if prev * math.exp(rh) >= TARGET:
            return "목표", TARGET, k
        prev *= math.exp(rc)
    return "시간청산", prev, len(bars) - 1


def slot_time(k):
    m = 10 * 60 + 15 + 5 * k + 5  # 봉이 끝나는 시각
    return f"{m // 60}:{m % 60:02d}"


def summarize(title, results):
    reasons = np.array([r[0] for r in results])
    pnl = np.array([r[1] - ENTRY for r in results])
    r_mult = pnl / RISK
    print(f"\n== {title} ==")
    for name in ("목표", "손절", "시간청산"):
        mask = reasons == name
        avg = pnl[mask].mean() if mask.any() else float("nan")
        print(f"  {name:6s}: {mask.mean():6.1%}  (평균 {avg:+.2f}달러)")
    tm = reasons == "시간청산"
    print(f"  시간청산 중 이익: {(pnl[tm] > 0).mean():.1%}")
    print(f"  이익 낸 비율 전체: {(pnl > 0).mean():.1%}")
    print(f"  주당 기대손익: {pnl.mean():+.3f}달러  = {r_mult.mean():+.3f}R")
    print(f"  손익 분포(주당): 5%={np.percentile(pnl,5):+.2f}  25%={np.percentile(pnl,25):+.2f}  "
          f"중앙={np.median(pnl):+.2f}  75%={np.percentile(pnl,75):+.2f}  95%={np.percentile(pnl,95):+.2f}")
    hit = np.array([r[2] for r in results])[reasons != "시간청산"]
    if hit.size:
        print(f"  목표/손절 도달 시각(중앙): {slot_time(int(np.median(hit)))}")
    return {"target": (reasons == "목표").mean(), "stop": (reasons == "손절").mean(),
            "time": tm.mean(), "ev": pnl.mean(), "evR": r_mult.mean()}


def main():
    days = load()
    actual = days.pop(TRADE_DAY)
    pool = np.stack(list(days.values()))  # (일수, 68, 3)
    n_days, n_slots, _ = pool.shape
    print(f"표본: {n_days}거래일 x {n_slots}개 시간대 (거래 당일 {TRADE_DAY} 제외)")

    reason, px, k = run_path(actual)
    print(f"\n실제 그날 결과: {reason} @ {px:.2f} ({slot_time(k)}), 주당 {px-ENTRY:+.2f}달러 = {(px-ENTRY)/RISK:+.2f}R")

    rng = np.random.default_rng(SEED)
    picks = rng.integers(0, n_days, size=(N_SIMS, n_slots))
    slot_idx = np.arange(n_slots)
    main_res = [run_path(pool[picks[i], slot_idx]) for i in range(N_SIMS)]
    summarize(f"시간대별 무작위 조합 {N_SIMS:,}회 (시드 {SEED})", main_res)

    # 참고: 하루 오후 전체를 통째로 가져오는 방식(봉 사이의 흐름·추세를 유지)
    whole = [run_path(pool[d]) for d in range(n_days)]
    summarize(f"참고: 실제 {n_days}일의 오후를 그대로 적용", whole)


if __name__ == "__main__":
    main()
