import json, os, sqlite3, time
import config as C
import memory

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trades.db')
positions = {}   # symbol -> open paper position; persisted in open_positions

def _db():
    con = sqlite3.connect(DB, timeout=15)
    con.execute('pragma busy_timeout=15000')
    con.execute('pragma journal_mode=WAL')
    con.execute('create table if not exists trades(id integer primary key, open_t real, close_t real, '
                'side text, entry real, stop real, tp real, exit real, qty real, pnl real, reason text, rsi real, fng integer)')
    have = {r[1] for r in con.execute('pragma table_info(trades)')}
    if 'symbol' not in have:
        con.execute('alter table trades add column symbol text')
    con.execute('create table if not exists open_positions(symbol text primary key, payload text not null, updated_t real not null)')
    return con

def _load_positions():
    con = _db()
    rows = con.execute('select symbol,payload from open_positions').fetchall()
    con.close()
    restored = {}
    for sym, payload in rows:
        try:
            p = json.loads(payload)
            required = ('side', 'entry', 'stop', 'stop0', 'tp', 'qty', 'r', 'open_t')
            if all(k in p for k in required) and p['r'] > 0 and p['qty'] > 0:
                restored[sym] = p
        except (TypeError, ValueError, KeyError):
            # Leave malformed rows in SQLite for manual recovery; never silently delete them.
            continue
    positions.update(restored)

def _persist_position(sym, p):
    con = _db()
    con.execute('insert into open_positions(symbol,payload,updated_t) values(?,?,?) '
                'on conflict(symbol) do update set payload=excluded.payload,updated_t=excluded.updated_t',
                (sym, json.dumps(p, separators=(',', ':')), time.time()))
    con.commit()
    con.close()

def stats():
    con = _db()
    n, w, tot = con.execute('select count(*), coalesce(sum(pnl>0),0), coalesce(sum(pnl),0) from trades').fetchone()
    day = time.time() - time.time() % 86400
    today = con.execute('select coalesce(sum(pnl),0) from trades where close_t>=?', (day,)).fetchone()[0]
    con.close()
    return {'n': n, 'wins': w, 'rate': (100 * w / n) if n else 0, 'total': tot, 'today': today,
            'balance': C.PAPER_BALANCE + tot}

def history(limit=15):
    con = _db()
    rows = con.execute("select coalesce(symbol,'ENAUSDT'),side,entry,stop,tp,exit,pnl,reason,rsi,fng,qty "
                       'from trades order by id desc limit ?', (limit,)).fetchall()
    con.close()
    keys = ['symbol', 'side', 'entry', 'stop', 'tp', 'exit', 'pnl', 'reason', 'rsi', 'fng', 'qty']
    out = [dict(zip(keys, r)) for r in rows]
    for r in out:
        r['pct'] = r['pnl'] / (r['entry'] * r['qty']) * 100 if r['entry'] and r['qty'] else 0
    return out

def marks(sym, limit=60):
    con = _db()
    rows = con.execute("select side,entry,exit,open_t,close_t,pnl,reason from trades "
                       "where coalesce(symbol,'ENAUSDT')=? order by id desc limit ?", (sym, limit)).fetchall()
    con.close()
    out = [dict(zip(['side', 'entry', 'exit', 'open_t', 'close_t', 'pnl', 'reason'], r)) for r in rows]
    p = positions.get(sym)
    if p:
        out.append({'side': p['side'], 'entry': p['entry'], 'open_t': p['open_t'], 'close_t': None})
    return out

def daily_loss_hit():
    # Include realized PnL today plus the latest marked unrealized PnL on open paper positions.
    realized = stats()['today']
    floating = 0.0
    for p in positions.values():
        mark = p.get('last_mark', p['entry'])
        d = 1 if p['side'] == 'long' else -1
        gross = (mark - p['entry']) * p['qty'] * d
        close_fee = (p['entry'] + mark) * p['qty'] * C.FEE_PCT / 100
        floating += gross - close_fee
    return realized + floating <= -C.PAPER_BALANCE * C.MAX_DAILY_LOSS_PCT / 100

def _fill_price(mark, order_side):
    # Conservative paper fill: half-spread plus configured slippage on every side.
    spread = max(0.0, float(getattr(C, 'PAPER_SPREAD_BPS', 2.0))) / 2
    slip = max(0.0, float(getattr(C, 'PAPER_SLIPPAGE_BPS', 1.0)))
    impact = (spread + slip) / 10000
    return mark * (1 + impact if order_side == 'buy' else 1 - impact)

def open_trade(sym, setup, price, rsi_val, fng, sid=None):
    if not C.PAPER_MODE:
        raise RuntimeError('Safety lock: this terminal supports paper trading only.')
    side, stop = setup['side'], setup['stop']
    if sym in positions or price <= 0:
        return False
    entry = _fill_price(price, 'buy' if side == 'long' else 'sell')
    dist = abs(entry - stop)
    if dist <= 0 or (side == 'long' and entry <= stop) or (side == 'short' and entry >= stop):
        return False
    qty = C.TRADE_SIZE_USD / entry
    tp = entry + dist * C.MIN_RR if side == 'long' else entry - dist * C.MIN_RR
    p = {'side': side, 'entry': entry, 'entry_mark': price, 'stop': stop, 'stop0': stop, 'tp': tp, 'qty': qty,
         'r': dist, 'open_t': time.time(), 'rsi': rsi_val, 'fng': fng,
         'sid': sid, 'mfe': 0.0, 'mae': 0.0, 'last_mark': price, 'tf': setup.get('tf', '15m')}
    con = _db()
    try:
        con.execute('insert into open_positions(symbol,payload,updated_t) values(?,?,?)',
                    (sym, json.dumps(p, separators=(',', ':')), time.time()))
        con.commit()
    except sqlite3.IntegrityError:
        con.rollback()
        con.close()
        return False
    con.close()
    positions[sym] = p
    return True

def close_trade(sym, price, reason):
    p = positions.get(sym)
    if not p:
        return False
    exit_price = _fill_price(price, 'sell' if p['side'] == 'long' else 'buy')
    d = 1 if p['side'] == 'long' else -1
    pnl = (exit_price - p['entry']) * p['qty'] * d - (p['entry'] + exit_price) * p['qty'] * C.FEE_PCT / 100
    con = _db()
    try:
        con.execute('begin immediate')
        con.execute('insert into trades(open_t,close_t,side,entry,stop,tp,exit,qty,pnl,reason,rsi,fng,symbol) '
                    'values(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (p['open_t'], time.time(), p['side'], p['entry'], p['stop0'], p['tp'], exit_price,
                     p['qty'], pnl, reason, p.get('rsi'), p.get('fng'), sym))
        con.execute('delete from open_positions where symbol=?', (sym,))
        con.commit()
    except Exception:
        con.rollback()
        con.close()
        raise
    con.close()
    positions.pop(sym, None)
    if p.get('sid'):
        memory.finish_taken(p['sid'], pnl, (exit_price - p['entry']) * d / p['r'], p['mfe'], p['mae'], reason)
    return True

def tick(sym, price, last_closed):
    # Check exits first; trail only after +1R using a fully closed trigger-timeframe candle.
    p = positions.get(sym)
    if not p:
        return
    long_ = p['side'] == 'long'
    p['last_mark'] = price
    gr = (price - p['entry']) * (1 if long_ else -1) / p['r']
    p['mfe'], p['mae'] = max(p['mfe'], gr), min(p['mae'], gr)
    if (long_ and price <= p['stop']) or (not long_ and price >= p['stop']):
        close_trade(sym, price, 'SL' if p['stop'] == p['stop0'] else 'trail'); return
    if (long_ and price >= p['tp']) or (not long_ and price <= p['tp']):
        close_trade(sym, price, 'TP'); return
    if time.time() - p['open_t'] > C.MAX_HOLD_MIN * 60:
        close_trade(sym, price, 'time'); return
    if last_closed:
        gain = (price - p['entry']) * (1 if long_ else -1)
        if gain >= p['r']:
            new = last_closed['l'] if long_ else last_closed['h']
            if (long_ and p['stop'] < new < price) or (not long_ and price < new < p['stop']):
                p['stop'] = new
    _persist_position(sym, p)

# Recover open positions on every process start; closed trade history is untouched.
_load_positions()
