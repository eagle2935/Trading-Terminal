"""Causal automatic trendline detection from confirmed swing pivots."""
from statistics import median


def _atr(candles, period=14):
    rows = candles[-period-1:]
    trs = []
    for i, c in enumerate(rows):
        prev = rows[i-1]['c'] if i else c['c']
        trs.append(max(c['h']-c['l'], abs(c['h']-prev), abs(c['l']-prev)))
    return sum(trs[-period:]) / max(1, len(trs[-period:]))


def _pivots(candles, side, left=3, right=3):
    out = []
    for i in range(left, len(candles)-right):
        v = candles[i]['l'] if side == 'support' else candles[i]['h']
        before = candles[i-left:i]
        after = candles[i+1:i+right+1]
        if side == 'support':
            ok = all(v <= x['l'] for x in before + after)
        else:
            ok = all(v >= x['h'] for x in before + after)
        if ok:
            out.append((i, candles[i]['t'], v))
    return out


def _best_line(candles, pivots, side, tolerance):
    if len(pivots) < 3:
        return None
    best = None
    # Candidate anchors are confirmed pivots. Evaluate only pivots at or after
    # the first anchor; no future candle is used before its close is confirmed.
    for a in range(max(0, len(pivots)-14), len(pivots)-2):
        for b in range(a+1, len(pivots)-1):
            i1, t1, p1 = pivots[a]
            i2, t2, p2 = pivots[b]
            if t2 <= t1:
                continue
            slope = (p2-p1)/(t2-t1)
            if (side == 'support' and slope <= 0) or (side == 'resistance' and slope >= 0):
                continue
            hits = []
            for idx, stamp, price in pivots[a:]:
                projected = p1 + slope*(stamp-t1)
                if abs(price-projected) <= tolerance:
                    hits.append((idx, stamp, price))
            if len(hits) < 3:
                continue
            # Reject lines with too many closes decisively through the line.
            broken = 0
            for c in candles[i1:]:
                projected = p1 + slope*(c['t']-t1)
                if side == 'support' and c['c'] < projected-tolerance*1.5:
                    broken += 1
                elif side == 'resistance' and c['c'] > projected+tolerance*1.5:
                    broken += 1
            if broken > max(1, int(len(candles[i1:])*0.08)):
                continue
            score = (len(hits), t2, -broken)
            if best is None or score > best[0]:
                first, last = hits[0], hits[-1]
                # Store projected prices at the displayed endpoints so every
                # consumer (chart and strategy gate) uses exactly the same slope.
                first_price = p1 + slope*(first[1]-t1)
                last_price = p1 + slope*(last[1]-t1)
                best = (score, {'kind': side, 't1': first[1], 'p1': first_price,
                                't2': last[1], 'p2': last_price,
                                'slope_per_hour': slope*3600000,
                                'touches': len(hits), 'tolerance': tolerance,
                                'confirmed': True})
    return best[1] if best else None


def detect_trendlines(candles, left=3, right=3):
    """Return ascending support and descending resistance with >=3 pivot touches."""
    if not isinstance(candles, (list, tuple)) or len(candles) < 40:
        return []
    closed = candles[:-1]  # callers may include the currently-forming candle
    if len(closed) < 40:
        return []
    tolerance = max(_atr(closed)*0.25, median([c['c'] for c in closed[-20:]])*0.0005)
    lines = []
    for side in ('support', 'resistance'):
        line = _best_line(closed, _pivots(closed, side, left, right), side, tolerance)
        if line:
            lines.append(line)
    return lines


def line_price(line, timestamp_ms):
    return line['p1'] + (line['p2']-line['p1'])/(line['t2']-line['t1'])*(timestamp_ms-line['t1'])
