"""SOXL vs SOXX 보유 시나리오 1만 회 (20일 묶음 부트스트랩, 시드 19)
데이터: Yahoo 일봉(수정주가). SOXL 하루 수익 = 3 x SOXX 하루 수익 - 실측 비용(약 연 6%).
반도체가 과거에 실제로 움직였던 20일 묶음을 무작위로 이어 붙여 3/6/12개월 경로를 만든다.
주의: 과거 표본의 평균 상승 추세(반도체 장기 상승)가 그대로 들어간다. 낙관적인 가정이다.
"""
import json, math, sys, time, urllib.request, datetime
import numpy as np

def load(t):
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{t}?interval=1d&period1=1270000000&period2={int(time.time())}"
    r = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})))["chart"]["result"][0]
    adj = r["indicators"]["adjclose"][0]["adjclose"]
    return {datetime.datetime.utcfromtimestamp(a).date(): c for a, c in zip(r["timestamp"], adj) if c}

s, x = load("SOXL"), load("SOXX"); days = sorted(set(s) & set(x))
sl = np.array([s[d] for d in days]); sx = np.array([x[d] for d in days])
rs = sl[1:] / sl[:-1] - 1; rx = sx[1:] / sx[:-1] - 1
ok = np.abs(rs - 3 * rx) < 0.05
cost = np.mean((3 * rx - rs)[ok])
rng = np.random.default_rng(19); N, B = 10000, 20
for name, pool in {"전체 2010~": rx, "최근 1년": rx[-252:]}.items():
    print(f"\n== {name}")
    for H, lab in ((63, "3개월"), (126, "6개월"), (252, "12개월")):
        nb = math.ceil(H / B); st = rng.integers(0, len(pool) - B, size=(N, nb))
        path = np.concatenate([pool[a:a + B] for a in st.ravel()]).reshape(N, nb * B)[:, :H]
        for nm, v in (("SOXX", np.prod(1 + path, 1) - 1), ("SOXL", np.prod(np.maximum(1 + 3 * path - cost, 0), 1) - 1)):
            print(f"  {lab} {nm} 중간 {np.median(v):+.0%} 손실 {np.mean(v<0):.0%} 반토막 {np.mean(v<=-.5):.0%} 2배 {np.mean(v>=1):.0%}")
