def ema(values, n):
    k = 2 / (n + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else v * k + prev * (1 - k)
        out.append(prev)
    return out

def rsi(closes, n=14):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0); losses += max(-d, 0)
    ag, al = gains / n, losses / n
    out[n] = 100 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
        out[i] = 100 if al == 0 else 100 - 100 / (1 + ag / al)
    return out

def macd(closes, fast=12, slow=26, signal=9):
    ef, es = ema(closes, fast), ema(closes, slow)
    line = [a - b for a, b in zip(ef, es)]
    sig = ema(line, signal)
    hist = [a - b for a, b in zip(line, sig)]
    return line, sig, hist

def pivots(candles, prd):
    # pivot high/low, needs prd candles on both sides, same as ta.pivothigh/pivotlow
    highs, lows = [], []
    for i in range(prd, len(candles) - prd):
        h = candles[i]['h']; l = candles[i]['l']
        window = candles[i - prd:i + prd + 1]
        if h >= max(c['h'] for c in window):
            highs.append((i, h))
        if l <= min(c['l'] for c in window):
            lows.append((i, l))
    return sorted(highs + lows)

def sr_channels(candles, prd, channel_w_pct, min_strength, max_sr, lookback):
    # follows the SRchannel Pine script: group pivots inside max width, count strength
    n = len(candles)
    piv = [(i, v) for i, v in pivots(candles, prd) if n - 1 - i <= lookback]
    if not piv:
        return []
    hi300 = max(c['h'] for c in candles[-300:])
    lo300 = min(c['l'] for c in candles[-300:])
    cwidth = (hi300 - lo300) * channel_w_pct / 100
    vals = [v for _, v in piv]
    groups = []
    for base in vals:
        lo = hi = base
        count = 0
        for cpp in vals:
            wd = hi - cpp if cpp <= hi else cpp - lo
            if wd <= cwidth:
                if cpp <= hi:
                    lo = min(lo, cpp)
                else:
                    hi = max(hi, cpp)
                count += 20
        # add touches by candles inside the channel
        touches = sum(1 for c in candles[-(lookback + 1):]
                      if (lo <= c['h'] <= hi) or (lo <= c['l'] <= hi))
        groups.append([count + touches, hi, lo])
    chosen = []
    groups.sort(reverse=True)
    for s, hi, lo in groups:
        if s < min_strength * 20:
            continue
        if any(not (hi < clo or lo > chi) for _, chi, clo in chosen):
            continue   # skip overlapping channels
        chosen.append((s, hi, lo))
        if len(chosen) >= max_sr:
            break
    return chosen   # list of (strength, top, bottom)
