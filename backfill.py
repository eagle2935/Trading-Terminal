# Teaches the memory from recent history: replays the strategy (15m levels + 1m/5m trigger candles)
# on every coin and records what would have happened. Run once (a few minutes), then again any time.
import bisect, sys
from datetime import datetime, timezone
import config as C, data, memory
from indicators import ema, rsi, macd, sr_channels
from pattern import check_trigger

MINS = {'1m': 1, '5m': 5}

def run(symbols=None, every=3):
    total = 0
    for sym in symbols or C.SYMBOLS:
        try:
            c15 = data.get_candles('15m', 1000, sym)
        except Exception as e:
            print(sym, 'skipped:', e); continue
        closes = [c['c'] for c in c15]
        e50, e200, r15, mh = ema(closes, 50), ema(closes, 200), rsi(closes), macd(closes)[2]
        t15 = [c['t'] for c in c15]
        cache = {}; found = 0
        for tf in C.TRIGGER_TFS:
            try:
                cs = data.get_candles(tf, 1000, sym)
            except Exception as e:
                print(sym, tf, 'skipped:', e); continue
            ahead = max(1, C.MAX_HOLD_MIN // MINS[tf])
            for i in range(25, len(cs) - 1):
                c = cs[i]
                # c['t'] is the trigger candle OPEN. Its information is available only
                # after its close; use the newest 15m candle whose close is no later
                # than that trigger close. Never use a still-forming 15m candle.
                trigger_close = c['t'] + MINS[tf] * 60000
                last_closed_15m_open = trigger_close - 15 * 60000
                j = bisect.bisect_right(t15, last_closed_15m_open) - 1
                if j < 320:
                    continue
                if j // every not in cache:
                    cache[j // every] = sr_channels(c15[max(0, j - 498):j + 1], C.PIVOT_PERIOD, C.CHANNEL_W_PCT, C.MIN_STRENGTH, C.MAX_SR, C.LOOKBACK)
                trig = check_trigger(c, cache[j // every])
                if not trig:
                    continue
                L, entry, stop = trig['side'] == 'long', trig['entry'], trig['stop']
                dist = abs(entry - stop)
                if dist / entry * 100 < C.MIN_STOP_PCT:
                    continue
                tp = entry + dist * C.MIN_RR if L else entry - dist * C.MIN_RR
                outcome = None
                for k in range(i + 1, min(len(cs), i + 1 + ahead)):    # stop is checked first = pessimistic
                    lo, hi = cs[k]['l'], cs[k]['h']
                    if (L and lo <= stop) or (not L and hi >= stop): outcome = 'loss'; break
                    if (L and hi >= tp) or (not L and lo <= tp): outcome = 'win'; break
                if not outcome:
                    continue
                vols = [x['v'] for x in cs[i - 20:i]]; price = c15[j]['c']
                inserted = memory.add_history(sym, dict(
                    t=c['t'] / 1000, symbol=sym, side=trig['side'], entry=entry, stop=stop, tp=tp, dist=dist, status='history',
                    shadow=outcome, outcome=outcome, r=C.MIN_RR if outcome == 'win' else -1.0, tf=tf,
                    hour=datetime.fromtimestamp(c['t'] / 1000, timezone.utc).hour, rsi=r15[j],
                    macd_al=int((mh[j] > 0) == L), trend=int((price > e50[j]) == L) + int((price > e200[j]) == L),
                    vol_ratio=c['v'] / (sum(vols) / len(vols)) if sum(vols) else 1, dist_pct=dist / entry * 100,
                    strength=trig['strength'], wick=trig['wick']))
                found += int(bool(inserted))
        total += found
        print('%-10s %d past trigger candles learned' % (sym, found))
    print('Done. %d new setups added to memory (existing history preserved; duplicates skipped).' % total)

if __name__ == '__main__':
    run(sys.argv[1:] or None)
