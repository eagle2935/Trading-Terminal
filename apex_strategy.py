"""APEX CONFLUENCE 2R pattern helpers.

This module only detects the proposed 15m two-candle pattern. It does not
place trades, choose stops/targets, or alter the existing baseline engine.
"""
DEFAULT_BODY_SIMILARITY_TOLERANCE = 0.20


def detect_opposite_similar_pair(candles, tolerance=DEFAULT_BODY_SIMILARITY_TOLERANCE):
    """Return a setup when the last two CLOSED candles are opposite and similar-sized.

    Candle body size is abs(close - open). Similarity is measured relative to
    the larger body: abs(body1-body2)/max(body1,body2) <= tolerance.
    The second candle determines direction: red -> short, green -> long.
    Doji candles and zero-sized bodies are rejected.
    """
    if not isinstance(candles, (list, tuple)) or len(candles) < 3:
        return None
    if not 0 <= tolerance < 1:
        raise ValueError("tolerance must be between 0 and 1")

    # Callers pass candles with the final item still forming; use only the
    # two candles immediately before it to avoid reading an unfinished candle.
    first, second = candles[-3], candles[-2]
    b1 = abs(float(first['c']) - float(first['o']))
    b2 = abs(float(second['c']) - float(second['o']))
    if b1 <= 0 or b2 <= 0:
        return None

    first_green = first['c'] > first['o']
    second_green = second['c'] > second['o']
    if first_green == second_green:
        return None

    similarity = abs(b1 - b2) / max(b1, b2)
    if similarity > tolerance:
        return None

    return {
        'side': 'long' if second_green else 'short',
        'first_body': b1,
        'second_body': b2,
        'similarity': round(similarity, 4),
        'tolerance': tolerance,
        'first_candle_time': first.get('t'),
        'second_candle_time': second.get('t'),
    }
