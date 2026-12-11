#!/usr/bin/env python3
"""거래량은 큰데 가격은 거의 안 움직이는 5분봉 알림 (휴대폰 + PC)

조건 (5분봉이 마감될 때마다 검사)
  1) 거래량 >= 같은 시간대 최근 20거래일 평균 x VOL_X  (기본 3배)
  2) |시가→종가 변동| <= 그 종목 최근 20거래일 5분봉 변동폭 중앙값 x MOVE_K  (기본 0.33)
     → 종목마다 평소 움직임이 달라서(GLD는 작고 SOXL은 큼) 각자 기준으로 잰다

알림
  - 휴대폰·PC: ntfy (무료). 휴대폰에 ntfy 앱 설치 → 아래 주제(topic) 구독.
    PC는 브라우저로 https://ntfy.sh/<topic> 열고 알림 허용, 또는 ntfy 데스크톱 앱.
  - PC 화면 알림도 따로 시도 (macOS: osascript, Windows: PowerShell 토스트, Linux: notify-send)
  - 같은 봉으로는 한 번만 울림

사용법
  python3 quiet_volume.py --topic 내주제이름            # 장중 감시 (1분마다 확인)
  python3 quiet_volume.py --topic 내주제이름 --test     # 알림 테스트 한 번 보내기
  python3 quiet_volume.py --backtest                    # 최근 60일에 몇 번 울렸을지 계산
  python3 quiet_volume.py --topic 내주제이름 --rebound  # 반등 신호(SOXX 20일선 회복, 주봉 RSI 30 복귀) 지금 점검
  (감시 모드는 장 마감 뒤 16:10에 반등 신호도 하루 한 번 자동 점검)
필요한 것: Python 3.8+, 인터넷. 설치할 패키지 없음. 주문은 절대 내지 않는다.
"""
import argparse
import datetime as dt
import json
import platform
import statistics
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict


def _ny_zone():
    """뉴욕 시간대. 윈도우처럼 시간대 데이터가 없으면 미국 서머타임 규칙으로 직접 계산."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:
        class _NY(dt.tzinfo):
            def _dst_on(self, d):
                y = d.year
                start = dt.datetime(y, 3, 8 + (6 - dt.date(y, 3, 8).weekday()) % 7, 2)   # 3월 둘째 일요일
                end = dt.datetime(y, 11, 1 + (6 - dt.date(y, 11, 1).weekday()) % 7, 2)   # 11월 첫째 일요일
                return start <= d.replace(tzinfo=None) < end

            def utcoffset(self, d):
                return dt.timedelta(hours=-4 if self._dst_on(d) else -5)

            def dst(self, d):
                return dt.timedelta(hours=1 if self._dst_on(d) else 0)

            def tzname(self, d):
                return "EDT" if self._dst_on(d) else "EST"
        return _NY()


TICKERS = ["SOXL", "SOXS", "QQQ", "SQQQ", "NVDA", "MSFT", "GOOGL", "GLD"]
VOL_X = 3.0
MOVE_K = 0.33
LOOKBACK_DAYS = 20
NY = _ny_zone()
UA = {"User-Agent": "Mozilla/5.0 (quiet-volume-alert)"}


def fetch_5m(symbol, rng="60d"):
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=5m&range={rng}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    bars = []
    for t, o, c, v in zip(res["timestamp"], q["open"], q["close"], q["volume"]):
        if None in (o, c, v) or v == 0:
            continue
        ts = dt.datetime.fromtimestamp(t, NY)
        if not (dt.time(9, 30) <= ts.time() < dt.time(16, 0)):
            continue
        bars.append({"ts": ts, "day": ts.date(), "slot": ts.strftime("%H:%M"),
                     "open": o, "close": c, "vol": v,
                     "move": abs(c - o) / o * 100})
    return bars


def evaluate(bars, idx, vol_x=VOL_X, move_k=MOVE_K):
    """bars[idx]가 조건을 만족하면 (거래량 배수, 변동%, 기준%) 반환, 아니면 None"""
    b = bars[idx]
    past_days = sorted({x["day"] for x in bars[:idx] if x["day"] < b["day"]})[-LOOKBACK_DAYS:]
    if len(past_days) < 10:
        return None
    keep = set(past_days)
    same_slot = [x["vol"] for x in bars[:idx] if x["day"] in keep and x["slot"] == b["slot"]]
    moves = [x["move"] for x in bars[:idx] if x["day"] in keep]
    if len(same_slot) < 10 or not moves:
        return None
    avg_vol = sum(same_slot) / len(same_slot)
    limit = statistics.median(moves) * move_k
    ratio = b["vol"] / avg_vol
    if ratio >= vol_x and b["move"] <= limit:
        return ratio, b["move"], limit
    return None


def notify(topic, title, body):
    if topic:
        try:
            req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode(),
                                         headers={"Title": title.encode("utf-8").decode("latin-1", "ignore") or "alert",
                                                  "Priority": "high", "Tags": "chart_with_upwards_trend"})
            urllib.request.urlopen(req, timeout=10)
        except Exception as e:  # 알림 실패가 감시를 멈추지 않게
            print(f"  (ntfy 전송 실패: {e})")
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.run(["osascript", "-e", f'display notification "{body}" with title "{title}" sound name "Glass"'], timeout=10)
        elif system == "Windows":
            ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null;"
                  "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
                  f"$x=$t.GetElementsByTagName('text');$x.Item(0).AppendChild($t.CreateTextNode('{title}'))>$null;"
                  f"$x.Item(1).AppendChild($t.CreateTextNode('{body}'))>$null;"
                  "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Python').Show([Windows.UI.Notifications.ToastNotification]::new($t))")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=15)
        else:
            subprocess.run(["notify-send", title, body], timeout=10)
    except Exception:
        pass
    print("\a", end="", flush=True)


def message(sym, b, hit):
    ratio, move, limit = hit
    title = f"{sym} 거래량 급증, 가격 정체"
    body = (f"{b['ts']:%m/%d %H:%M} 5분봉: 거래량 {ratio:.1f}배, 변동 {move:.2f}% "
            f"(기준 {limit:.2f}% 이하), 종가 {b['close']:.2f}")
    return title, body


def backtest(tickers, vol_x, move_k):
    print(f"조건: 거래량 >= 같은 시간대 {LOOKBACK_DAYS}일 평균 x{vol_x}, 변동 <= 평소 중앙값 x{move_k}")
    for sym in tickers:
        bars = fetch_5m(sym)
        days = sorted({b["day"] for b in bars})
        hits = [(bars[i], h) for i in range(len(bars)) if (h := evaluate(bars, i, vol_x, move_k))]
        tested = max(len(days) - 10, 1)
        last = ", ".join(f"{b['ts']:%m/%d %H:%M}" for b, _ in hits[-3:]) or "-"
        print(f"  {sym:6s} {len(hits):3d}회 / {tested}일 (하루 {len(hits)/tested:.2f}회)  최근: {last}")


REBOUND_MA_SYMBOL = "SOXX"
REBOUND_RSI_SYMBOLS = ["SOXL", "SOXX", "NVDA"]
STATE_FILE = __import__("pathlib").Path(__file__).with_name(".rebound_state.json")


def fetch_daily(symbol):
    url = f"https://query2.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1y"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    out = []
    for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
        if c is not None:
            out.append((dt.datetime.fromtimestamp(t, NY).date(), c))
    return out


def weekly_rsi(daily, n=14):
    """주 마지막 거래일 종가로 주봉을 만들고 RSI(단순평균) 계산. (지난주 RSI, 이번주 RSI)"""
    weeks = {}
    for d, c in daily:
        weeks[d.isocalendar()[:2]] = c
    closes = list(weeks.values())

    def rsi(cs):
        if len(cs) < n + 1:
            return float("nan")  # 주봉이 너무 적으면 판단 보류
        ch = [cs[i] - cs[i - 1] for i in range(len(cs) - n, len(cs))]
        up = sum(x for x in ch if x > 0); dn = -sum(x for x in ch if x < 0)
        return 100.0 if dn == 0 else 100 - 100 / (1 + up / dn)
    return rsi(closes[:-1]), rsi(closes)


def rebound_check(topic, quiet=False):
    """반등 신호 2가지. 새로 충족된 날에만 알림 (상태 파일로 중복 방지)."""
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    lines = []
    daily = fetch_daily(REBOUND_MA_SYMBOL)
    c = [x[1] for x in daily]
    ma_now, ma_prev = sum(c[-20:]) / 20, sum(c[-21:-1]) / 20
    day = str(daily[-1][0])
    status = "위" if c[-1] > ma_now else "아래"
    lines.append(f"{REBOUND_MA_SYMBOL} 종가 {c[-1]:.2f}, 20일선 {ma_now:.2f} ({status})")
    if c[-2] <= ma_prev and c[-1] > ma_now and state.get("ma") != day:
        state["ma"] = day
        notify(topic, f"{REBOUND_MA_SYMBOL} 20일선 회복", f"{day} 종가 {c[-1]:.2f}가 20일 평균 {ma_now:.2f} 위로 올라섰습니다.")
        lines.append("  → 알림 보냄: 20일선 회복")
    for sym in REBOUND_RSI_SYMBOLS:
        prev, now = weekly_rsi(fetch_daily(sym))
        lines.append(f"{sym} 주봉 RSI {prev:.0f} → {now:.0f}")
        key = f"rsi_{sym}"
        if prev < 30 <= now and state.get(key) != day:
            state[key] = day
            notify(topic, f"{sym} 주봉 RSI 30 위로 복귀", f"{day} 기준 주봉 RSI {prev:.0f} → {now:.0f}. 과매도 구간 탈출 신호입니다.")
            lines.append(f"  → 알림 보냄: {sym} RSI 복귀")
    STATE_FILE.write_text(json.dumps(state))
    if not quiet:
        print("[반등 신호 점검] " + " | ".join(lines))
    return lines


def market_open(now):
    return now.weekday() < 5 and dt.time(9, 35) <= now.time() <= dt.time(16, 5)


def watch(tickers, topic, vol_x, move_k):
    seen = set()
    rebound_done = None
    print(f"감시 시작: {', '.join(tickers)} | 거래량 x{vol_x}, 변동 <= 평소 x{move_k} | 주문은 내지 않음")
    try:
        rebound_check(topic)
    except Exception as e:
        print(f"반등 신호 점검 오류: {e}")
    while True:
        now = dt.datetime.now(NY)
        # 장 마감 뒤 하루 한 번 반등 신호 점검
        if now.weekday() < 5 and now.time() >= dt.time(16, 10) and rebound_done != now.date():
            try:
                rebound_check(topic)
                rebound_done = now.date()
            except Exception as e:
                print(f"반등 신호 점검 오류: {e}")
        if not market_open(now):
            print(f"{now:%m/%d %H:%M} 장 시간이 아님. 5분 뒤 다시 확인.", end="\r")
            time.sleep(300)
            continue
        for sym in tickers:
            try:
                bars = fetch_5m(sym, "1mo")
            except Exception as e:
                print(f"{sym} 데이터 오류: {e}")
                continue
            # 마지막 봉은 아직 안 끝났을 수 있으니, 끝난 봉만 본다
            closed = [i for i, b in enumerate(bars) if b["ts"] + dt.timedelta(minutes=5) <= now]
            for i in closed[-2:]:
                key = (sym, bars[i]["ts"])
                if key in seen:
                    continue
                seen.add(key)
                hit = evaluate(bars, i, vol_x, move_k)
                if hit:
                    title, body = message(sym, bars[i], hit)
                    print(f"\n[알림] {title} | {body}")
                    notify(topic, title, body)
        time.sleep(60)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tickers", default=",".join(TICKERS))
    ap.add_argument("--topic", help="ntfy 주제 이름 (남이 추측하기 어렵게, 예: soxl-alert-7f3k9)")
    ap.add_argument("--vol-x", type=float, default=VOL_X)
    ap.add_argument("--move-k", type=float, default=MOVE_K)
    ap.add_argument("--backtest", action="store_true")
    ap.add_argument("--test", action="store_true", help="테스트 알림 한 번 보내고 끝")
    ap.add_argument("--rebound", action="store_true", help="반등 신호(SOXX 20일선, 주봉 RSI 30)만 지금 점검")
    a = ap.parse_args()
    tickers = [t.strip().upper() for t in a.tickers.split(",") if t.strip()]
    if a.rebound:
        rebound_check(a.topic)
    elif a.backtest:
        backtest(tickers, a.vol_x, a.move_k)
    elif a.test:
        notify(a.topic, "테스트 알림", "휴대폰과 PC에 이 알림이 보이면 설정 완료입니다.")
        print("테스트 알림을 보냈습니다.")
    else:
        if not a.topic:
            print("휴대폰 알림을 받으려면 --topic 을 주세요. (지금은 PC 알림만)")
        watch(tickers, a.topic, a.vol_x, a.move_k)


if __name__ == "__main__":
    sys.exit(main())
