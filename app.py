import json, os, re, threading, time, webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import config as C, data, paper, memory, backtest, workspace, strategies, trendlines, apex_strategy
from indicators import ema, rsi, macd, sr_channels
from pattern import check_trigger

HERE = os.path.dirname(os.path.abspath(__file__))
S = {'mode': 'PAPER', 'errors': {}, 'tfs': C.TIMEFRAMES}
# scan = 15m levels per coin | small = last closed 1m/5m candle | seen = last trigger candle checked | last = last trigger per coin
K = {'scan': {}, 'prices': {}, 'prices_t': 0, 'chg': {}, 'i': 0, 'small': {}, 'seen': {}, 'last': {}}
VIEW = {'symbol': C.SYMBOLS[0], 'tf': '1m'}
SNAP = b'{}'
POOL = ThreadPoolExecutor(8)

def news_events():
    now = datetime.now(timezone.utc)
    out = []
    for e in K.get('cal', []):
        if e['impact'] == 'High' and e['country'] in C.NEWS_CURRENCIES:
            dt = datetime.fromisoformat(e['dt'].replace('Z', '+00:00'))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            mins = (dt.astimezone(timezone.utc) - now).total_seconds() / 60
            if mins > -30:
                out.append({'title': e['title'], 'country': e['country'], 'mins': round(mins),
                            'forecast': e['forecast'], 'previous': e['previous']})
    return sorted(out, key=lambda x: x['mins'])[:5]

def news_lock():
    return any(-10 <= n['mins'] <= C.NEWS_LOCK_MIN for n in news_events())

def apex_news_lock():
    # APEX keeps the full 30-minute pre/post high-impact USD event blackout.
    now = datetime.now(timezone.utc)
    for event in K.get('cal', []):
        if event.get('impact') != 'High' or event.get('country') not in C.NEWS_CURRENCIES:
            continue
        dt = datetime.fromisoformat(event['dt'].replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        mins = (dt.astimezone(timezone.utc) - now).total_seconds() / 60
        if -30 <= mins <= C.NEWS_LOCK_MIN:
            return True
    return False

def liq_feat():
    lq = S.get('liq')
    return {'liq_bias': lq['bias'], 'liq_spike': lq['spike']} if lq and time.time() - lq['t'] < 10800 else {}

def do_book():
    sym = VIEW['symbol']
    bids, asks = data.get_orderbook(20, sym)
    tr = data.get_recent_trades(40, sym)
    S['bids'], S['asks'], S['trades'] = bids[:10], asks[:10], tr[-25:][::-1]

def do_candles():
    sym, tf = VIEW['symbol'], VIEW['tf']
    cs = data.get_candles(tf, 499, sym)
    closes = [c['c'] for c in cs]
    m, sg, h = macd(closes)
    S['candles'], S['ema50'], S['ema200'] = cs, ema(closes, 50), ema(closes, 200)
    S['channels'] = sr_channels(cs, C.PIVOT_PERIOD, C.CHANNEL_W_PCT, C.MIN_STRENGTH, C.MAX_SR, C.LOOKBACK)
    S['trendlines'] = (K.get('scan', {}).get(sym) or {}).get('trendlines', [])
    S['rsi'] = rsi(closes)[-1]
    S['macd'] = {'line': m[-1], 'signal': sg[-1], 'hist': h[-1]}
    S['symbol'], S['tf'] = sym, tf

def do_scan():
    # 15m context, one coin per call: the support/resistance channels and the confirmation numbers
    sym = C.SYMBOLS[K['i'] % len(C.SYMBOLS)]; K['i'] += 1
    cs = data.get_candles('15m', 499, sym)
    closed = cs[:-1]                         # exclude the still-forming 15m candle
    closes = [c['c'] for c in closed]
    K['scan'][sym] = {'chs': sr_channels(closed, C.PIVOT_PERIOD, C.CHANNEL_W_PCT, C.MIN_STRENGTH, C.MAX_SR, C.LOOKBACK),
                      'rsi': rsi(closes)[-1], 'e50': ema(closes, 50)[-1], 'e200': ema(closes, 200)[-1],
                      'mh': macd(closes)[2][-1], 'closed': closed[-1], 'candles': cs,
                      'trendlines': trendlines.detect_trendlines(cs), 't': time.time()}
    if sym == VIEW['symbol']:
        S['trendlines'] = K['scan'][sym]['trendlines']

def handle_trigger(sym, tf, trig, cs, sc, price, fng, news_guard=None):
    side, stop, L = trig['side'], trig['stop'], trig['side'] == 'long'
    dist = abs(price - stop)
    if dist <= 0 or (L and price <= stop) or (not L and price >= stop) or dist / price * 100 < C.MIN_STOP_PCT:
        return                                       # stop already broken or too tight to survive fees
    vols = [x['v'] for x in cs[-22:-2]]
    c = cs[-2]
    feat = dict({'side': side, 'symbol': sym, 'tf': tf, 'rsi': sc['rsi'], 'macd_al': int((sc['mh'] > 0) == L),
                 'trend': int((price > sc['e50']) == L) + int((price > sc['e200']) == L),
                 'vol_ratio': c['v'] / (sum(vols) / len(vols)) if vols and sum(vols) else 1,
                 'strength': trig['strength'], 'wick': trig['wick'], 'hour': datetime.now(timezone.utc).hour,
                 'fng': fng, 'dist_pct': dist / price * 100}, **liq_feat())
    est = memory.score(feat)
    if abs(price - trig['entry']) > C.MAX_CHASE_R * dist: why = 'price moved'
    elif (news_guard or news_lock)(): why = 'news'
    elif paper.daily_loss_hit(): why = 'daily loss'
    elif len(paper.positions) >= C.MAX_POSITIONS: why = 'max positions'
    elif est[1] >= C.MEMORY_MIN_SAMPLES and est[0] < C.MIN_WIN_PROB: why = 'memory'
    else: why = ''
    setup = {'side': side, 'stop': stop, 'tf': tf}
    rec = {'side': side, 'entry': price, 'stop': stop, 'tp': price + (dist * C.MIN_RR if L else -dist * C.MIN_RR),
           'tf': tf, 't': time.time(), 'est': {'p': est[0], 'n': est[1]}}
    if why:
        memory.log_setup(sym, setup, price, feat, 'skipped', why, est)
        rec['state'] = 'skipped (%s)' % why
        S['note'] = '%s %s %s trigger skipped (%s). Now watching what price does.' % (sym, tf, side, why)
    else:
        sid = memory.log_setup(sym, setup, price, feat, 'taken', '', est)
        if sid and paper.open_trade(sym, setup, price, sc['rsi'], fng, sid):
            rec['state'] = 'TAKEN'
            S['note'] = 'Paper trade opened: %s %s on %s (memory %.0f%%, learned from %d)' % (sym, side, tf, est[0] * 100, est[1])
        else:
            rec['state'] = 'not opened'
            if sid: memory.cancel(sid)
    K['last'][sym] = rec

def run_trigger(tf):
    # Never create a paper entry from stale market prices, for either strategy.
    if time.time() - K.get('prices_t', 0) > 10:
        S['errors']['prices'] = 'Price feed stale; new entries paused.'
        return
    # APEX is the complete confluence stack: the 15m reversal + trendline +
    # 15m S/R + 1m/5m wick rejection + EMA/RSI/MACD/volume gates.
    # Baseline execution below remains unchanged.
    selected = strategies.get_state().get('selected', 'baseline_2r')
    if selected == 'apex_confluence_2r':
        for sym in C.SYMBOLS:
            sc = K['scan'].get(sym)
            price = K['prices'].get(sym)
            if not sc or time.time() - sc['t'] > 600 or sym in paper.positions or not price:
                continue
            candles = sc.get('candles') or []
            setup = apex_strategy.detect_setup(candles, sc.get('trendlines', []))
            if not setup:
                continue

            side = setup['side']
            # Strict directional stack: price > EMA50 > EMA200 for longs,
            # inverse for shorts. RSI and MACD must agree with direction.
            e50, e200, rsi_value, macd_hist = sc.get('e50'), sc.get('e200'), sc.get('rsi'), sc.get('mh')
            if None in (e50, e200, rsi_value, macd_hist):
                continue
            if side == 'long':
                if not (price > e50 > e200 and rsi_value > 50 and macd_hist > 0):
                    continue
            else:
                if not (price < e50 < e200 and rsi_value < 50 and macd_hist < 0):
                    continue

            # The old strategy's confirmed closed 1m/5m rejection candle
            # remains the actual execution trigger, at a 15m S/R channel.
            cs = data.get_candles(tf, 25, sym)
            if not cs or len(cs) < 22:
                continue
            trigger_candle = cs[-2]
            seen_key = ('apex', tf, sym)
            if K['seen'].get(seen_key) == trigger_candle['t']:
                continue
            K['seen'][seen_key] = trigger_candle['t']
            trig = check_trigger(trigger_candle, sc.get('chs', []))
            if not trig or trig['side'] != side:
                continue

            prior_volumes = [x['v'] for x in cs[-22:-2]]
            avg_volume = sum(prior_volumes) / len(prior_volumes) if prior_volumes else 0
            volume_ratio = trigger_candle['v'] / avg_volume if avg_volume else 0
            if volume_ratio < 1.2:
                continue

            # Retain the original 0.03% wick buffer, 0.15% minimum stop,
            # 0.5R chase cap, memory gate, 2R target, fees and paper safeguards.
            apex_trig = dict(trig, entry=trigger_candle['c'],
                             strength=max(trig['strength'], setup['trendline_touches']),
                             wick=trig['wick'])
            handle_trigger(sym, tf, apex_trig, cs, sc, price,
                           (S.get('ctx') or {}).get('fng'), news_guard=apex_news_lock)
        return

    def fetch(sym):
        try: return sym, data.get_candles(tf, 25, sym)
        except Exception as e: S['errors']['trigger'] = '%s %s' % (sym, str(e)[:60]); return sym, None
    pr, fng = K['prices'], (S.get('ctx') or {}).get('fng')
    if time.time() - K.get('prices_t', 0) > 10:
        S['errors']['prices'] = 'Price feed stale; new entries paused.'
        return
    for sym, cs in POOL.map(fetch, C.SYMBOLS):
        if not cs or len(cs) < 5:
            continue
        c = cs[-2]                                   # last CLOSED candle (the last one is still forming)
        K['small'][(sym, tf)] = c
        if K['seen'].get((sym, tf)) == c['t']:
            continue
        K['seen'][(sym, tf)] = c['t']
        sc = K['scan'].get(sym)
        if not sc or time.time() - sc['t'] > 600 or sym in paper.positions or not pr.get(sym):
            continue
        trig = check_trigger(c, sc['chs'])
        if trig:
            handle_trigger(sym, tf, trig, cs, sc, pr[sym], fng)

def step_triggers():
    now = time.time(); minute = int(now // 60)
    if now % 60 < C.TRIGGER_DELAY_S or K.get('m_done') == minute:
        return
    K['m_done'] = minute
    for tf, mins in (('1m', 1), ('5m', 5)):
        if tf in C.TRIGGER_TFS and minute % mins == 0:
            try:
                run_trigger(tf); S['errors'].pop('trigger', None) if tf == C.TRIGGER_TFS[-1] else None
            except Exception as e:
                S['errors']['trigger'] = str(e)[:90]

def do_liq(): S['liq'] = data.get_liquidations()

def step_liq():
    auto = C.LIQ_POLL_MIN > 0 and C.CMC_API_KEY and time.time() - K.get('t_liq', 0) >= C.LIQ_POLL_MIN * 60
    if K.pop('liq_now', False) or auto:
        K['t_liq'] = time.time()
        try:
            do_liq(); S['errors'].pop('liq', None)
        except Exception as e:
            S['errors']['liq'] = str(e)[:90]

def do_mem(): S['mem'], S['skips'] = memory.summary(), memory.recent(10)
def do_prices():
    K['prices'] = data.get_prices()
    K['prices_t'] = time.time()
def do_24h(): K['chg'] = data.get_24h()
def do_ctx(): S['ctx'] = data.get_context()
def do_cstats(): S['cstats'] = data.get_coin_stats([s[:-4] for s in C.SYMBOLS])
def archive_news(events):
    """Append observed calendar events locally; never overwrite an existing archive."""
    path = os.path.join(HERE, 'news_history.json')
    try:
        saved = json.load(open(path, encoding='utf-8'))
        if not isinstance(saved, list): saved = []
    except (OSError, ValueError):
        saved = []
    known = {(e.get('dt'), e.get('title'), e.get('country')) for e in saved if isinstance(e, dict)}
    for event in events:
        key = (event.get('dt'), event.get('title'), event.get('country'))
        if key not in known:
            saved.append(event); known.add(key)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(saved, f)
    os.replace(tmp, path)

def do_cal():
    K['cal'] = data.get_calendar()
    archive_news(K['cal'])
    K['cal_updated'] = time.time()
    K.pop('cal_error', None)

def step(name, every, fn):
    if time.time() - K.get('t_' + name, 0) < every:
        return
    K['t_' + name] = time.time()
    try:
        fn(); S['errors'].pop(name, None)
    except Exception as e:
        S['errors'][name] = str(e)[:90]

def decide():
    pr = K['prices']
    if not pr:
        return
    age = time.time() - K.get('prices_t', 0)
    if age > 10:
        S['errors']['prices'] = 'Price feed stale (%.1fs); trade management and new entries paused.' % age
        return
    S['feed_age_s'] = round(age, 1)
    S['errors'].pop('prices', None)
    for sym in list(paper.positions):
        if pr.get(sym):
            paper.tick(sym, pr[sym], K['small'].get((sym, paper.positions[sym].get('tf', '15m'))))
    S['news'], S['lock'] = news_events(), news_lock()
    memory.tick_shadows(pr)
    vs = VIEW['symbol']; rec = K['last'].get(vs)
    S['setup'] = dict(rec, age=int(time.time() - rec['t'])) if rec and time.time() - rec['t'] < 900 else None
    S['est'] = rec['est'] if S['setup'] else None
    sc, p = K['scan'].get(vs), pr.get(vs)
    S['levels'] = None
    if sc and p:
        S['levels'] = {'sup': max([t for _, t, b in sc['chs'] if t <= p], default=None),
                       'res': min([b for _, t, b in sc['chs'] if b >= p], default=None),
                       'inch': any(b <= p <= t for _, t, b in sc['chs'])}
    S['coins'] = [{'s': s, 'p': pr.get(s), 'c': K['chg'].get(s), 'setup': (K['last'].get(s) or {}).get('side') if time.time() - (K['last'].get(s) or {}).get('t', 0) < 300 else None,
                   'pos': (paper.positions.get(s) or {}).get('side')} for s in C.SYMBOLS]
    S['positions'] = [dict(q, symbol=s) for s, q in paper.positions.items()]
    S['stats'], S['hist'] = paper.stats(), paper.history(15)
    S['marks'], S['marks_sym'], S['size'] = paper.marks(vs) + memory.marks(vs), vs, C.TRADE_SIZE_USD

def worker():
    global SNAP
    while True:
        v = (VIEW['symbol'], VIEW['tf'])
        if v != K.get('view'):     # user changed coin or timeframe: drop old data, refetch now
            K['view'] = v
            for k in ('candles', 'ema50', 'ema200', 'channels', 'bids', 'asks', 'trades', 'macd', 'rsi', 'symbol', 'tf'):
                S.pop(k, None)
            K['t_book'] = K['t_candles'] = 0
        step('prices', 1, do_prices); step('book', 2, do_book); step('candles', 3, do_candles)
        step('scan', 1, do_scan); step('mem', 2, do_mem); step_liq(); step('24h', 15, do_24h)
        step('ctx', 300, do_ctx); step('cstats', 300, do_cstats); step('cal', 3600, do_cal)
        try:
            step_triggers(); decide()
        except Exception as e:
            S['errors']['decide'] = str(e)[:90]
        S['ts'], S['cmc'] = time.time(), data.credits()
        SNAP = json.dumps(S, default=str).encode()
        time.sleep(1)

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/api/state':
            q = parse_qs(u.query)
            sym, tf = q.get('symbol', [''])[0], q.get('tf', [''])[0]
            if sym in C.SYMBOLS: VIEW['symbol'] = sym
            if tf in C.TIMEFRAMES: VIEW['tf'] = tf
            body, ct = SNAP, 'application/json'
        elif u.path == '/api/strategies':
            body, ct = json.dumps(strategies.get_state(), default=str).encode(), 'application/json'
        elif u.path == '/api/workspace':
            body, ct = json.dumps(workspace.get_workspace(), default=str).encode(), 'application/json'
        elif u.path == '/api/fx/usd-eur':
            body, ct = json.dumps(data.get_usd_eur_rate()).encode(), 'application/json'
        elif u.path == '/api/calendar/economic':
            updated = K.get('cal_updated')
            payload = {'ok': True, 'events': K.get('cal', []), 'source': 'Forex Factory calendar feed',
                       'updated_at': updated, 'stale': not updated or time.time() - updated > 7200,
                       'error': S.get('errors', {}).get('cal') or K.get('cal_error')}
            body, ct = json.dumps(payload, default=str).encode(), 'application/json'
        elif u.path == '/api/backtest':
            try: res = json.load(open(backtest.OUT))
            except Exception:
                try: res = json.load(open(backtest.LEGACY_OUT))
                except Exception: res = None
            body, ct = json.dumps({'progress': backtest.PROGRESS, 'result': res}).encode(), 'application/json'
        elif u.path == '/api/backtest_run':
            q = parse_qs(u.query)
            def num(k, lo, hi, d):
                try: return min(hi, max(lo, float(q.get(k, [d])[0])))
                except Exception: return d
            if not backtest.PROGRESS['running']:
                backtest.PROGRESS['running'] = True
                p = {'days': int(num('days', 1, 14, 7)), 'rr': num('rr', .5, 6, C.MIN_RR), 'min_stop_pct': num('min_stop', 0, 3, C.MIN_STOP_PCT),
                     'fee_pct': num('fee', 0, .3, C.FEE_PCT), 'trail': q.get('trail', ['1'])[0] == '1'}
                threading.Thread(target=backtest.run, args=(p,), daemon=True).start()
            body, ct = b'{"ok":true}', 'application/json'
        elif u.path == '/api/liq_refresh':
            K['liq_now'] = True; body, ct = b'{"ok":true}', 'application/json'
        elif u.path in ('/', '/index.html'):
            body, ct = open(os.path.join(HERE, 'dashboard.html'), 'rb').read(), 'text/html; charset=utf-8'
        else:
            self.send_error(404); return
        self.send_response(200)
        self.send_header('Content-Type', ct); self.send_header('Cache-Control', 'no-store')
        self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        origin = self.headers.get('Origin')
        allowed = origin in (None, 'http://127.0.0.1:%d' % C.PORT, 'http://localhost:%d' % C.PORT)
        res = {'ok': False, 'error': 'not allowed'}
        path = urlparse(self.path).path
        if allowed:
            try:
                payload = json.loads(self.rfile.read(min(int(self.headers.get('Content-Length', 0) or 0), 20000)) or b'{}')
                if path == '/api/backtest/delete':
                    if backtest.PROGRESS.get('running'):
                        res = {'ok': False, 'error': 'backtest is running; wait until it finishes'}
                    else:
                        deleted_result = False
                        cache_deleted = 0
                        for result_path in (backtest.OUT, backtest.LEGACY_OUT):
                            if os.path.isfile(result_path):
                                os.remove(result_path); deleted_result = True
                        if os.path.isdir(backtest.CACHE):
                            for name in os.listdir(backtest.CACHE):
                                if re.fullmatch(r'[A-Z0-9]+_(?:1m|5m|15m)_\d+_\d+\.json', name):
                                    target = os.path.join(backtest.CACHE, name)
                                    if os.path.isfile(target):
                                        os.remove(target); cache_deleted += 1
                        res = {'ok': True, 'result_deleted': deleted_result, 'cache_files_deleted': cache_deleted}
                elif path == '/api/setkey':
                    key = str(payload.get('key', '')).strip().strip('"\'')
                    if re.fullmatch(r'[A-Za-z0-9-]{20,80}', key):
                        C.save_env('CMC_API_KEY', key); C.CMC_API_KEY = key; K['liq_now'] = True
                        res = {'ok': True}
                    else:
                        res = {'ok': False, 'error': 'that does not look like a key (letters, numbers, dashes only)'}
                elif path == '/api/strategies/select':
                    selected = strategies.select_strategy(payload.get('strategy_id'))
                    res = {'ok': True, 'selected': selected}
                elif path == '/api/workspace/item':
                    item_id = workspace.save_item(payload.get('kind'), payload.get('title'), payload.get('body', ''), payload.get('event_at'), payload.get('id'), payload.get('priority', 'Medium'), payload.get('symbol', ''), payload.get('journal', {}))
                    res = {'ok': True, 'id': item_id}
                elif path == '/api/workspace/complete':
                    workspace.complete_item(payload.get('id'), payload.get('completed', True))
                    res = {'ok': True}
                elif path == '/api/workspace/delete':
                    workspace.delete_item(payload.get('kind'), payload.get('id'))
                    res = {'ok': True}
                elif path == '/api/workspace/settings':
                    res = {'ok': True, 'settings': workspace.save_settings(payload.get('settings', {}))}
                else:
                    res = {'ok': False, 'error': 'unknown endpoint'}
            except (ValueError, TypeError) as e:
                res = {'ok': False, 'error': str(e)}
            except Exception:
                res = {'ok': False, 'error': 'request failed'}
        body = json.dumps(res).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass

def main():
    if not C.PAPER_MODE:
        raise RuntimeError('Safety lock: this terminal supports paper trading only.')
    try:   # drop coins that are not trading on Binance futures
        ok = data.get_trading_symbols()
        S['missing'] = [s for s in C.SYMBOLS if s not in ok]
        C.SYMBOLS[:] = [s for s in C.SYMBOLS if s in ok]
        VIEW['symbol'] = C.SYMBOLS[0]
        if S['missing']: print('Skipped (not trading on Binance futures):', ', '.join(S['missing']))
    except Exception as e:
        print('Could not verify coin list:', e)
    threading.Thread(target=worker, daemon=True).start()
    url = 'http://127.0.0.1:%d' % C.PORT
    print('Dashboard:', url, '(PAPER mode, no real orders). Ctrl+C to stop.')
    try: webbrowser.open(url)
    except Exception: pass
    ThreadingHTTPServer(('127.0.0.1', C.PORT), H).serve_forever()

if __name__ == '__main__':
    main()
