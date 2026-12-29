from data import get_candles
from indicators import ema, rsi, macd, sr_channels
from pattern import check_setup
import config as C

cs = get_candles('15m', 500)
channels = sr_channels(cs, C.PIVOT_PERIOD, C.CHANNEL_W_PCT, C.MIN_STRENGTH, C.MAX_SR, C.LOOKBACK)
closes = [c['c'] for c in cs]
print('price', closes[-1])
print('EMA50', round(ema(closes, 50)[-1], 5), 'EMA200', round(ema(closes, 200)[-1], 5))
print('RSI', round(rsi(closes)[-1], 1))
print('S/R channels (strength, top, bottom):')
for s, t, b in channels:
    print('  ', s, t, b)
print('setup:', check_setup(cs, channels))
