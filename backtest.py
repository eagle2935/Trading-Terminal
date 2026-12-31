# Replays the strategy on past candles: 15m support/resistance channels + 1m/5m trigger candle,
# same stop, target, trailing stop, time stop and fees as the paper trader.
#   python backtest.py 7                      (last 7 days, all coins)
#   python backtest.py 14 MIN_RR=1.5 TRIG_WICK_PCT=0.6      (try other settings)
import bisect, json, os, sys, time
from datetime import datetime, timezone
import config as C, data, memory
from indicators import ema, rsi, macd, sr_channels
from pattern import check_trigger

HERE = os.path.dirname(os.path.abspath(__file__))
OUT, LEGACY_OUT, CACHE = os.path.join(HERE, 'runtime', 'backtest_result.json'), os.path.join(HERE, 'backtest_result.json'), os.path.join(HERE, 'cache')
MINS = {'1m': 1, '5m': 5}
PROGRESS = {'running': False, 'msg': '', 'pct': 0}
NEWS_ARCHIVE = os.path.join(HERE, 'news_history.json')

def load_news_archive():
    try:
        rows = json.load(open(NEWS_ARCHIVE, encoding='utf-8'))
        return [e for e in rows if isinstance(e, dict) and e.get('dt') and e.get('impact') == 'High'
                and e.get('country') in C.NEWS_CURRENCIES]
    except (OSError, ValueError, TypeError):
        return []

def news_locked(timestamp_ms, events):
    stamp = timestamp_ms / 1000
    for event in events:
        try:
            dt = datetime.fromisoformat(event['dt'].replace('Z', '+00:00'))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            mins = (dt.timestamp() - stamp) / 60
            if -10 <= mins <= C.NEWS_LOCK_MIN:
                return True
        except (KeyError, TypeError, ValueError):
            continue
    return False

def defaults():
    return dict(days=7, rr=C.MIN_RR, min_stop_pct=C.MIN_STOP_PCT, fee_pct=C.FEE_PCT, spread_bps=C.PAPER_SPREAD_BPS, slippage_bps=C.PAPER_SLIPPAGE_BPS, hold_min=C.MAX_HOLD_MIN,
                stop_buf_pct=C.STOP_BUFFER_PCT, trail=True, every=4, size=C.TRADE_SIZE_USD, max_chase=C.MAX_CHASE_R,
                tfs=list(C.TRIGGER_TFS), max_pos=C.MAX_POSITIONS)

def load(sym, tf, start, end):
    os.makedirs(CACHE, exist_ok=True)
    f = os.path.join(CACHE, '%s_%s_%d_%d.json' % (sym, tf, start // 86400000, end // 86400000))   # same day = reuse download
    if os.path.exists(f):
        return json.load(open(f))
    cs = data.get_candles_range(sym, tf, start, end)
    json.dump(cs, open(f, 'w'))
    return cs

def sim_coin(sym, p, c15, small, funding_rates=(), news_events=()):
    t15, trades, cache = [c['t'] for c in c15], [], {}
    for tf, cs in small.items():
        mins = MINS[tf]; ahead = max(1, int(p['hold_min'] // mins)); busy = -1
        for i in range(25, len(cs) - 2):
            if i <= busy:
                continue
            c = cs[i]
            j = bisect.bisect_right(t15, c['t'] + mins * 60000 - 900000) - 1      # last 15m candle already closed
            if j < 320:
                continue
            if j // p['every'] not in cache:
                cache[j // p['every']] = sr_channels(c15[max(0, j - 498):j + 1], C.PIVOT_PERIOD, C.CHANNEL_W_PCT, C.MIN_STRENGTH, C.MAX_SR, C.LOOKBACK)
            trig = check_trigger(c, cache[j // p['every']])
            if not trig:
                continue
            L = trig['side'] == 'long'; d = 1 if L else -1
            entry_mark = cs[i + 1]['o']                                             # enter on the next candle's open
            entry_impact = (max(0.0, p['spread_bps']) / 2 + max(0.0, p['slippage_bps'])) / 10000
            entry = entry_mark * (1 + entry_impact if L else 1 - entry_impact)
            stop0 = c['l'] - c['c'] * p['stop_buf_pct'] / 100 if L else c['h'] + c['c'] * p['stop_buf_pct'] / 100
            dist = abs(entry - stop0)
            if dist <= 0 or (L and entry <= stop0) or (not L and entry >= stop0) or dist / entry * 100 < p['min_stop_pct'] \
                    or abs(entry - c['c']) > p['max_chase'] * dist:
                continue
            closes = [x['c'] for x in c15[max(0, j - 220):j + 1]]
            vols = [x['v'] for x in c15[max(0, j - 22):j - 1]]
            mline, msignal, mhist = macd(closes)
            rsi_values = rsi(closes)
            e50, e200 = ema(closes, 50), ema(closes, 200)
            cctx = c15[j]
            feat = {'side': trig['side'], 'symbol': sym, 'tf': tf,
                    'rsi': rsi_values[-1], 'macd_al': int((mhist[-1] > 0) == L),
                    'trend': int((entry > e50[-1]) == L) + int((entry > e200[-1]) == L),
                    'vol_ratio': cctx['v'] / (sum(vols) / len(vols)) if vols and sum(vols) else 1,
                    'strength': trig.get('strength', 0), 'wick': trig.get('wick', 0),
                    'hour': datetime.fromtimestamp(cs[i + 1]['t'] / 1000, timezone.utc).hour,
                    'fng': None, 'dist_pct': dist / entry * 100, 'liq_bias': None, 'liq_spike': None}
            mem_est, mem_n = memory.score_at(feat, cs[i + 1]['t'] / 1000)
            if mem_n >= C.MEMORY_MIN_SAMPLES and mem_est < C.MIN_WIN_PROB:
                busy = i + 1
                continue
            if news_locked(cs[i + 1]['t'], news_events):
                busy = i + 1
                continue
            tp, stop, exit_p, reason = entry + d * dist * p['rr'], stop0, None, 'time'
            last = min(len(cs) - 1, i + ahead)
            for k in range(i + 1, last + 1):
                x = cs[k]
                if (L and x['l'] <= stop) or (not L and x['h'] >= stop):          # stop first = pessimistic
                    exit_p = min(stop, x['o']) if L else max(stop, x['o']); reason = 'SL' if stop == stop0 else 'trail'; break
                if (L and x['h'] >= tp) or (not L and x['l'] <= tp):
                    exit_p, reason = tp, 'TP'; break
                if p['trail'] and (x['c'] - entry) * d / dist >= 1:
                    new = x['l'] if L else x['h']
                    if (L and stop < new < x['c']) or (not L and x['c'] < new < stop):
                        stop = new
            if exit_p is None:
                k, exit_p = last, cs[last]['c']
            exit_mark = exit_p
            exit_impact = (max(0.0, p['spread_bps']) / 2 + max(0.0, p['slippage_bps'])) / 10000
            exit_p = exit_mark * (1 - exit_impact if L else 1 + exit_impact)
            qty = p['size'] / entry
            fee = (entry + exit_p) * qty * p['fee_pct'] / 100
            t0, t1 = cs[i + 1]['t'], cs[k]['t'] + mins * 60000
            funding_fee = sum(p['size'] * float(fr['rate']) * (1 if L else -1)
                              for fr in funding_rates if t0 < fr['t'] <= t1)
            pnl = (exit_p - entry) * qty * d - fee - funding_fee
            busy = k
            trades.append({'sym': sym, 'tf': tf, 'side': trig['side'], 't0': t0, 't1': t1,
                           'entry': entry, 'entry_mark': entry_mark, 'exit': exit_p, 'exit_mark': exit_mark, 'pnl': pnl, 'fee': fee, 'funding': funding_fee, 'r': (exit_p - entry) * d / dist, 'reason': reason,
                           'hour': datetime.fromtimestamp(c['t'] / 1000, timezone.utc).hour})
    return trades

def portfolio(trades, max_pos):
    kept, open_ = [], []
    for t in sorted(trades, key=lambda x: x['t0']):
        open_ = [o for o in open_ if o['t1'] > t['t0']]
        if any(o['sym'] == t['sym'] for o in open_) or len(open_) >= max_pos:
            continue
        kept.append(t); open_.append(t)
    return kept

def stats(tr):
    w, l = [t for t in tr if t['pnl'] > 0], [t for t in tr if t['pnl'] <= 0]
    gp, gl = sum(t['pnl'] for t in w), -sum(t['pnl'] for t in l)
    eq = peak = dd = streak = worst = 0; curve = []
    for t in sorted(tr, key=lambda x: x['t1']):
        eq += t['pnl']; peak = max(peak, eq); dd = max(dd, peak - eq); curve.append([t['t1'], round(eq, 3)])
        streak = streak + 1 if t['pnl'] <= 0 else 0; worst = max(worst, streak)
    n = len(tr)
    step = max(1, len(curve) // 300)
    return {'n': n, 'wins': len(w), 'rate': len(w) / n * 100 if n else 0, 'net': sum(t['pnl'] for t in tr),
            'fees': sum(t['fee'] for t in tr), 'funding': sum(t.get('funding', 0) for t in tr), 'avg_win': gp / len(w) if w else 0, 'avg_loss': -gl / len(l) if l else 0,
            'pf': gp / gl if gl else None, 'exp': sum(t['pnl'] for t in tr) / n if n else 0,
            'exp_r': sum(t['r'] for t in tr) / n if n else 0, 'max_dd': dd, 'worst_streak': worst, 'curve': curve[::step]}

def group(tr, key):
    g = {}
    for t in tr: g.setdefault(key(t), []).append(t)
    return sorted([{'k': str(k), 'n': len(v), 'rate': sum(x['pnl'] > 0 for x in v) / len(v) * 100, 'net': sum(x['pnl'] for x in v)}
                   for k, v in g.items()], key=lambda x: -x['net'])

def run(p=None, symbols=None):
    p = dict(defaults(), **(p or {}))
    PROGRESS.update(running=True, msg='starting', pct=0)
    try:
        now, day = int(time.time() * 1000), 86400000
        start = (now // day - int(p['days'])) * day
        syms, allt, skipped, funding_missing = symbols or list(C.SYMBOLS), [], [], []
        news_archive = load_news_archive()
        for n, sym in enumerate(syms):
            PROGRESS.update(msg='%s (%d of %d)' % (sym, n + 1, len(syms)), pct=int(n / len(syms) * 100))
            try:
                c15 = load(sym, '15m', start - 5 * day, now)
                try:
                    rates = data.get_funding_rates(sym, start, now)
                except Exception as funding_error:
                    rates = []; funding_missing.append('%s: %s' % (sym, str(funding_error)[:60]))
                allt += sim_coin(sym, p, c15, {tf: load(sym, tf, start, now) for tf in p['tfs']}, rates, news_archive)
            except Exception as e:
                skipped.append('%s: %s' % (sym, str(e)[:50]))
        tr = portfolio(allt, p['max_pos']); s = stats(tr)
        verdict = ('Only %d trades: too few to judge anything.' % s['n'] if s['n'] < 30 else
                   '%s after fees: net $%.2f, profit factor %s. This is past data on simulated fills, not a promise.' %
                   ('PROFITABLE' if s['net'] > 0 else 'LOSING', s['net'], 'n/a' if s['pf'] is None else '%.2f' % s['pf']))
        res = {'params': p, 'when': time.time(), 'coins': len(syms) - len(skipped), 'skipped': skipped, 'candidates': len(allt),
               'funding': {'included': not funding_missing, 'missing_symbols': funding_missing},
               'replay': {'memory': 'point-in-time local trades.db outcomes', 'news_archive_events': len(news_archive),
                          'news_archive_status': 'partial archive; only observed events can be replayed' if news_archive else 'unavailable; no historical news lock applied'},
               'summary': s, 'verdict': verdict, 'by_coin': group(tr, lambda t: t['sym'].replace('USDT', '')),
               'by_tf': group(tr, lambda t: t['tf']), 'by_side': group(tr, lambda t: t['side']),
               'by_hour': sorted(group(tr, lambda t: '%02d-%02d UTC' % (t['hour'] // 4 * 4, t['hour'] // 4 * 4 + 4)), key=lambda x: x['k']),
               'by_reason': group(tr, lambda t: t['reason']), 'trades': tr}
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, 'w', encoding='utf-8') as f:
            json.dump(res, f)
        PROGRESS.update(msg='done', pct=100)
        return res
    finally:
        PROGRESS['running'] = False

def show(res):
    s = res['summary']
    print('\n%d days, %d coins, %s | %d trades (%d signals before the max-positions limit)' % (res['params']['days'], res['coins'], res['params']['tfs'], s['n'], res['candidates']))
    print('win rate %.1f%% | net $%.2f | fees $%.2f | profit factor %s | expectancy $%.3f (%.2fR) per trade' % (s['rate'], s['net'], s['fees'], s['pf'] and round(s['pf'], 2), s['exp'], s['exp_r']))
    print('funding costs $%.4f' % s.get('funding', 0))
    print('avg win $%.2f | avg loss $%.2f | max drawdown $%.2f | worst losing streak %d' % (s['avg_win'], s['avg_loss'], s['max_dd'], s['worst_streak']))
    for name in ('by_coin', 'by_tf', 'by_side', 'by_reason'):
        print(name[3:].upper().ljust(8), ' | '.join('%s n=%d %.0f%% $%.2f' % (g['k'], g['n'], g['rate'], g['net']) for g in res[name][:8]))
    print('\n' + res['verdict'])

if __name__ == '__main__':
    import pattern
    args, p = sys.argv[1:], {}
    if args and args[0].replace('.', '').isdigit():
        p['days'] = float(args.pop(0))
    for a in args:                                   # KEY=VALUE overrides of any setting in config.py
        k, v = a.split('=', 1); v = float(v)
        setattr(C, k, v); setattr(pattern, k, v)
    show(run(p))
