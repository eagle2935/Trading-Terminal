from config import *

def small_wick_candle(c):
    body = abs(c['c'] - c['o'])
    rng = c['h'] - c['l']
    if rng == 0:
        return None
    upper = c['h'] - max(c['o'], c['c'])
    lower = min(c['o'], c['c']) - c['l']
    small = body <= rng * SMALL_BODY_PCT
    if small and lower >= max(body, rng * 0.05) * WICK_TO_BODY and lower > upper:
        return 'long'
    if small and upper >= max(body, rng * 0.05) * WICK_TO_BODY and upper > lower:
        return 'short'
    return None

def check_setup(candles, channels):
    # uses closed candles only: signal candle then 2 confirmation candles
    if len(candles) < 5:
        return None
    sig, c1, c2 = candles[-4], candles[-3], candles[-2]
    side = small_wick_candle(sig)
    if side is None:
        return None
    green = lambda c: c['c'] > c['o']
    red = lambda c: c['c'] < c['o']
    if side == 'long' and not (green(c1) and green(c2)):
        return None
    if side == 'short' and not (red(c1) and red(c2)):
        return None
    # must sit on a support (long) or resistance (short)
    near, best = False, 0
    for s, top, bot in channels:
        pad = top * TOUCH_PCT
        # wick may pierce the level, but the candle must close back on the right side
        if side == 'long' and sig['l'] <= top + pad and sig['c'] >= bot - pad:
            near = True; best = max(best, s)
        if side == 'short' and sig['h'] >= bot - pad and sig['c'] <= top + pad:
            near = True; best = max(best, s)
    if not near:
        return None
    entry = c2['c']
    stop = sig['l'] if side == 'long' else sig['h']
    dist = abs(entry - stop)
    if dist <= 0:
        return None
    tp = entry + dist * MIN_RR if side == 'long' else entry - dist * MIN_RR
    body = abs(sig['c'] - sig['o']); rng = sig['h'] - sig['l']
    wick = (min(sig['o'], sig['c']) - sig['l'] if side == 'long' else sig['h'] - max(sig['o'], sig['c'])) / max(body, rng * 0.05)
    return {'side': side, 'entry': entry, 'stop': stop, 'tp': tp, 'strength': best, 'wick': round(wick, 2)}

def check_trigger(c, channels):
    """one CLOSED 1m/5m candle: small body + big wick, touching a 15m channel. returns the trade idea or None"""
    rng = c['h'] - c['l']
    if rng <= 0 or c['c'] <= 0 or rng / c['c'] * 100 < MIN_RANGE_PCT:
        return None
    body = abs(c['c'] - c['o'])
    upper, lower = c['h'] - max(c['o'], c['c']), min(c['o'], c['c']) - c['l']
    if body > rng * TRIG_BODY_PCT:
        return None
    base = max(body, rng * 0.05)
    if lower >= rng * TRIG_WICK_PCT and lower >= WICK_TO_BODY * base and lower > upper:
        side, wick = 'long', lower
    elif upper >= rng * TRIG_WICK_PCT and upper >= WICK_TO_BODY * base and upper > lower:
        side, wick = 'short', upper
    else:
        return None
    best = 0
    for s, top, bot in channels:
        pad = top * TRIG_TOUCH
        if side == 'long' and c['l'] <= top + pad and c['c'] >= bot - pad:
            best = max(best, s)
        if side == 'short' and c['h'] >= bot - pad and c['c'] <= top + pad:
            best = max(best, s)
    if not best:
        return None
    buf = c['c'] * STOP_BUFFER_PCT / 100
    return {'side': side, 'entry': c['c'], 'stop': c['l'] - buf if side == 'long' else c['h'] + buf,
            'strength': best, 'wick': round(wick / base, 2)}
