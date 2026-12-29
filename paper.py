import os, sqlite3, time
import config as C
import memory

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trades.db')
positions = {}   # symbol -> open paper position

def _db():
    con = sqlite3.connect(DB)
    con.execute('create table if not exists trades(id integer primary key, open_t real, close_t real, '
                'side text, entry real, stop real, tp real, exit real, qty real, pnl real, reason text, rsi real, fng integer)')
    try:
        con.execute('alter table trades add column symbol text')   # upgrade older database
    except sqlite3.OperationalError:
        pass
    return con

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
    return stats()['today'] <= -C.PAPER_BALANCE * C.MAX_DAILY_LOSS_PCT / 100

def open_trade(sym, setup, price, rsi_val, fng, sid=None):
    side, stop = setup['side'], setup['stop']
    dist = abs(price - stop)
    if sym in positions or dist <= 0 or (side == 'long' and price <= stop) or (side == 'short' and price >= stop):
        return False
    qty = C.TRADE_SIZE_USD / price      # fixed 100 USDT position
    tp = price + dist * C.MIN_RR if side == 'long' else price - dist * C.MIN_RR
    positions[sym] = {'side': side, 'entry': price, 'stop': stop, 'stop0': stop, 'tp': tp, 'qty': qty,
                      'r': dist, 'open_t': time.time(), 'rsi': rsi_val, 'fng': fng,
                      'sid': sid, 'mfe': 0.0, 'mae': 0.0, 'tf': setup.get('tf', '15m')}
    return True

def close_trade(sym, price, reason):
    p = positions.pop(sym)
    d = 1 if p['side'] == 'long' else -1
    pnl = (price - p['entry']) * p['qty'] * d - (p['entry'] + price) * p['qty'] * C.FEE_PCT / 100   # net of fees
    con = _db()
    con.execute('insert into trades(open_t,close_t,side,entry,stop,tp,exit,qty,pnl,reason,rsi,fng,symbol) '
                'values(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (p['open_t'], time.time(), p['side'], p['entry'], p['stop0'], p['tp'], price,
                 p['qty'], pnl, reason, p['rsi'], p['fng'], sym))
    con.commit(); con.close()
    if p.get('sid'):
        memory.finish_taken(p['sid'], pnl, (price - p['entry']) * d / p['r'], p['mfe'], p['mae'], reason)

def tick(sym, price, last_closed):
    # check SL/TP, then trail the stop behind the last closed 15m candle after 1R profit
    p = positions.get(sym)
    if not p:
        return
    long_ = p['side'] == 'long'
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
