"""APEX CONFLUENCE 2R: 15m opposite-candle pattern + trendline confirmation."""
DEFAULT_BODY_SIMILARITY_TOLERANCE = 0.20
STOP_BUFFER_PCT = 0.03


def detect_opposite_similar_pair(candles, tolerance=DEFAULT_BODY_SIMILARITY_TOLERANCE):
    """Detect the last two closed candles; final candle in input is still forming."""
    if not isinstance(candles, (list, tuple)) or len(candles) < 3:
        return None
    if not 0 <= tolerance < 1:
        raise ValueError("tolerance must be between 0 and 1")
    first, second = candles[-3], candles[-2]
    b1 = abs(float(first['c']) - float(first['o']))
    b2 = abs(float(second['c']) - float(second['o']))
    if b1 <= 0 or b2 <= 0:
        return None
    first_green = first['c'] > first['o']
    second_green = second['c'] > second['o']
    if first_green == second_green:
        return None
    similarity = abs(b1-b2)/max(b1,b2)
    if similarity > tolerance:
        return None
    return {'side': 'long' if second_green else 'short',
            'first_body': b1, 'second_body': b2,
            'similarity': round(similarity, 4),
            'first_candle_time': first.get('t'),
            'second_candle_time': second.get('t')}


def detect_setup(candles, lines, tolerance=DEFAULT_BODY_SIMILARITY_TOLERANCE):
    """Return APEX setup only when the pair rejects a matching 3-touch trendline."""
    pair = detect_opposite_similar_pair(candles, tolerance)
    if not pair:
        return None
    second = candles[-2]
    side = pair['side']
    wanted = 'support' if side == 'long' else 'resistance'
    candidates = [line for line in (lines or [])
                  if line.get('kind') == wanted and line.get('confirmed')
                  and line.get('touches', 0) >= 3 and line.get('t2', 0) < second['t']]
    if not candidates:
        return None
    # Prefer the line with most confirmed touches, then the most recent anchor.
    candidates.sort(key=lambda line: (line.get('touches', 0), line.get('t2', 0)), reverse=True)
    for line in candidates:
        t1, t2 = line['t1'], line['t2']
        if t2 <= t1:
            continue
        projected = line['p1'] + (line['p2']-line['p1'])/(t2-t1)*(second['t']-t1)
        band = max(float(line.get('tolerance', 0)), second['c']*0.0005)
        touch_price = second['l'] if side == 'long' else second['h']
        if abs(touch_price-projected) > band*1.5:
            continue
        stop = (second['l'] - second['c']*STOP_BUFFER_PCT/100 if side == 'long'
                else second['h'] + second['c']*STOP_BUFFER_PCT/100)
        return dict(pair, stop=stop, trendline_kind=wanted,
                    trendline_touches=line['touches'],
                    trendline_price=projected,
                    trendline_distance=abs(touch_price-projected),
                    trendline_t1=t1, trendline_t2=t2)
    return None
