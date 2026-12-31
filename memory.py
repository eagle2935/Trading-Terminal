import os, sqlite3, time
import config as C

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trades.db')
TEXT = ('symbol', 'side', 'status', 'reason', 'shadow', 'outcome', 'tf')
COLS = ['t', 'symbol', 'side', 'entry', 'stop', 'tp', 'dist', 'status', 'reason', 'shadow', 'outcome', 'r', 'mfe', 'mae',
        'r15', 'r30', 'r60', 'r120', 't_end', 'p_est', 'n_est', 'hour', 'rsi', 'macd_al', 'trend', 'fng',
        'vol_ratio', 'dist_pct', 'strength', 'wick', 'liq_bias', 'liq_spike', 'tf']
watching = {}      # skipped setups that are still being watched
_c = {'t': 0, 'cnt': {}, 'n': 0, 'w': 0, 'dirty': True, 'loaded': False}

def _db():
    con = sqlite3.connect(DB)
    con.execute('create table if not exists setups(id integer primary key, ' +
                ', '.join(c + (' text' if c in TEXT else ' real') for c in COLS) + ')')
    have = {r[1] for r in con.execute('pragma table_info(setups)')}
    for c in COLS:                                   # additive upgrades; preserve all existing rows
        if c not in have:
            con.execute('alter table setups add column ' + c + (' text' if c in TEXT else ' real'))
    have = {r[1] for r in con.execute('pragma table_info(setups)')}
    if 'history_key' not in have:
        con.execute('alter table setups add column history_key text')
    con.execute("create unique index if not exists idx_setups_history_key on setups(history_key) "
                "where status='history' and history_key is not null")
    return con

def _ensure():
    if _c['loaded']:
        return
    _c['loaded'] = True
    con = _db()
    rows = con.execute("select id," + ','.join(COLS) + " from setups where shadow='watching'").fetchall()
    con.close()
    for r in rows:
        w = dict(zip(['id'] + COLS, r)); w.update(mfe=w['mfe'] or 0.0, mae=w['mae'] or 0.0, r_now=0.0)
        watching[w['id']] = w

def buckets(f):
    s = f['side']
    r, fg, v, d, st, h = f.get('rsi'), f.get('fng'), f.get('vol_ratio') or 1, f.get('dist_pct') or 0, f.get('strength') or 0, f.get('hour')
    rb = 'na' if r is None else '<30' if r < 30 else '30-50' if r < 50 else '50-70' if r < 70 else '70+'
    fb = 'na' if fg is None else 'fear' if fg < 25 else 'weak' if fg < 45 else 'mid' if fg < 60 else 'greed'
    return [s + '|rsi=' + rb, s + '|trend=%d' % (f.get('trend') or 0), s + '|macd=%d' % (f.get('macd_al') or 0),
            s + '|fng=' + fb, s + '|vol=' + ('low' if v < .8 else 'normal' if v < 1.5 else 'high'),
            s + '|stop=' + ('tight' if d < .5 else 'mid' if d < 1.2 else 'wide'),
            s + '|channel=' + ('weak' if st < 60 else 'mid' if st < 120 else 'strong'),
            s + '|liq=' + ('na' if f.get('liq_bias') is None else 'longs hit' if f['liq_bias'] > .3 else 'shorts hit' if f['liq_bias'] < -.3 else 'balanced'),
            'liqsize=' + ('na' if f.get('liq_spike') is None else 'spike' if f['liq_spike'] >= 2.5 else 'calm'),
            'tf=' + str(f.get('tf') or '15m'), 'wick=' + ('<3' if (f.get('wick') or 0) < 3 else '3-6' if f['wick'] < 6 else '6+'),
            'hour=' + ('na' if h is None else str(int(h) // 4 * 4)), 'coin=%s|%s' % (f.get('symbol'), s)]

def _refresh():
    if not _c['dirty'] and time.time() - _c['t'] < 60:
        return
    con = _db()
    rows = con.execute("select side,symbol,hour,rsi,macd_al,trend,fng,vol_ratio,dist_pct,strength,liq_bias,liq_spike,wick,tf,outcome from setups "
                       "where outcome in ('win','loss') order by id desc limit 3000").fetchall()
    con.close()
    cnt, n, w = {}, 0, 0
    for r in rows:
        f = dict(zip(['side', 'symbol', 'hour', 'rsi', 'macd_al', 'trend', 'fng', 'vol_ratio', 'dist_pct', 'strength', 'liq_bias', 'liq_spike', 'wick', 'tf'], r))
        win = r[14] == 'win'; n += 1; w += win
        for b in buckets(f):
            c = cnt.setdefault(b, [0, 0]); c[0] += 1; c[1] += win
    _c.update(cnt=cnt, n=n, w=w, t=time.time(), dirty=False)

def score(feat):
    """returns (estimated win chance, number of finished setups learned from)"""
    _ensure(); _refresh()
    k, n, w = C.MEMORY_K, _c['n'], _c['w']
    p0 = (w + 4) / (n + 10)
    num, den = 0.5 * p0, 0.5
    for b in buckets(feat):
        nb, wb = _c['cnt'].get(b, (0, 0))
        if nb:
            wt = nb / (nb + k); num += wt * (wb + k * p0) / (nb + k); den += wt
    return num / den, n

def score_at(feat, timestamp):
    """Point-in-time memory score using only outcomes completed by timestamp (no look-ahead)."""
    con = _db()
    rows = con.execute(
        "select side,symbol,hour,rsi,macd_al,trend,fng,vol_ratio,dist_pct,strength,liq_bias,liq_spike,wick,tf,outcome "
        "from setups where outcome in ('win','loss') and t_end is not null and t_end<=? "
        "order by t_end desc limit 3000", (float(timestamp),)).fetchall()
    con.close()
    cnt, n, w = {}, 0, 0
    for row in rows:
        f = dict(zip(['side','symbol','hour','rsi','macd_al','trend','fng','vol_ratio','dist_pct','strength','liq_bias','liq_spike','wick','tf'], row))
        win = row[14] == 'win'; n += 1; w += int(win)
        for bucket in buckets(f):
            c = cnt.setdefault(bucket, [0, 0]); c[0] += 1; c[1] += int(win)
    k = C.MEMORY_K
    p0 = (w + 4) / (n + 10)
    num, den = 0.5 * p0, 0.5
    for bucket in buckets(feat):
        nb, wb = cnt.get(bucket, (0, 0))
        if nb:
            wt = nb / (nb + k)
            num += wt * (wb + k * p0) / (nb + k); den += wt
    return num / den, n

def log_setup(sym, setup, price, feat, status, reason, est):
    _ensure()
    side, stop = setup['side'], setup['stop']
    dist = abs(price - stop)
    if dist <= 0 or (side == 'long' and price <= stop) or (side == 'short' and price >= stop):
        return None
    tp = price + dist * C.MIN_RR if side == 'long' else price - dist * C.MIN_RR
    row = dict(t=time.time(), symbol=sym, side=side, entry=price, stop=stop, tp=tp, dist=dist, status=status, reason=reason,
               shadow='watching' if status == 'skipped' else None, p_est=est[0], n_est=est[1], hour=feat.get('hour'),
               rsi=feat.get('rsi'), macd_al=feat.get('macd_al'), trend=feat.get('trend'), fng=feat.get('fng'),
               vol_ratio=feat.get('vol_ratio'), dist_pct=dist / price * 100, strength=feat.get('strength'), wick=feat.get('wick'),
               liq_bias=feat.get('liq_bias'), liq_spike=feat.get('liq_spike'), tf=feat.get('tf'))
    con = _db()
    sid = con.execute('insert into setups(%s) values(%s)' % (','.join(row), ','.join('?' * len(row))), list(row.values())).lastrowid
    con.commit(); con.close()
    if status == 'skipped':
        watching[sid] = dict(row, id=sid, mfe=0.0, mae=0.0, r15=None, r30=None, r60=None, r120=None, r_now=0.0)
    return sid

def cancel(sid):
    con = _db(); con.execute('delete from setups where id=?', (sid,)); con.commit(); con.close()

def add_history(sym, row):
    # Stable key makes repeated backfills idempotent without deleting prior learning rows.
    row = dict(row)
    row.setdefault('history_key', '%s|%s|%s' % (sym, row.get('tf', ''), int(row.get('t', 0) * 1000)))
    con = _db()
    cur = con.execute('insert or ignore into setups(%s) values(%s)' %
                      (','.join(row), ','.join('?' * len(row))), list(row.values()))
    inserted = cur.rowcount == 1
    con.commit(); con.close()
    if inserted: _c['dirty'] = True
    return inserted

def clear_history(sym):
    # Retained for compatibility only. Backfills must never erase historical outcomes.
    return 0

def finish_taken(sid, pnl, r, mfe, mae, reason):
    con = _db()
    con.execute('update setups set outcome=?, r=?, mfe=?, mae=?, t_end=?, reason=? where id=?',
                ('win' if pnl > 0 else 'loss', r, mfe, mae, time.time(), reason, sid))
    con.commit(); con.close(); _c['dirty'] = True

def tick_shadows(prices):
    """the eyes: follow every skipped setup with live prices until it would have hit TP or SL"""
    _ensure()
    now = time.time(); con = None
    for sid, w in list(watching.items()):
        price = prices.get(w['symbol'])
        if not price:
            continue
        d = 1 if w['side'] == 'long' else -1
        r = (price - w['entry']) * d / w['dist']
        w['r_now'], w['mfe'], w['mae'] = r, max(w['mfe'], r), min(w['mae'], r)
        upd = {}
        for m, col in ((15, 'r15'), (30, 'r30'), (60, 'r60'), (120, 'r120')):
            if w.get(col) is None and now - w['t'] >= m * 60:
                w[col] = r; upd[col] = r
        res = 'loss' if r <= -1 else 'win' if r >= C.MIN_RR else 'timeout' if now - w['t'] >= C.MAX_HOLD_MIN * 60 else None
        if res:
            upd.update(shadow=res, outcome=res, r=r, mfe=w['mfe'], mae=w['mae'], t_end=now)
            del watching[sid]; _c['dirty'] = True
        if upd:
            con = con or _db()
            con.execute('update setups set ' + ','.join(k + '=?' for k in upd) + ' where id=?', list(upd.values()) + [sid])
    if con:
        con.commit(); con.close()

def summary():
    _ensure(); _refresh()
    con = _db()
    q = lambda sql: con.execute(sql).fetchone()
    taken = q("select count(*), coalesce(sum(outcome='win'),0) from setups where status='taken' and outcome in ('win','loss')")
    shadow = q("select count(*), coalesce(sum(outcome='win'),0) from setups where status='skipped' and outcome in ('win','loss')")
    hist = q("select count(*), coalesce(sum(outcome='win'),0) from setups where status='history'")
    mem = q("select count(*), coalesce(sum(outcome='loss'),0), coalesce(sum(outcome='win'),0) from setups "
            "where status='skipped' and reason='memory' and outcome in ('win','loss')")
    con.close()
    good = [(b, v[1] / v[0], v[0]) for b, v in _c['cnt'].items() if v[0] >= 5]
    good.sort(key=lambda x: -x[1])
    n = _c['n']
    return {'n': n, 'rate': _c['w'] / n if n else 0, 'taken': list(taken), 'shadow': list(shadow), 'history': list(hist),
            'memskip': list(mem), 'watching': len(watching), 'active': n >= C.MEMORY_MIN_SAMPLES,
            'min_n': C.MEMORY_MIN_SAMPLES, 'min_p': C.MIN_WIN_PROB, 'best': good[:3], 'worst': good[::-1][:3]}

def recent(limit=10):
    _ensure()
    con = _db()
    rows = con.execute("select id,symbol,side,reason,shadow,outcome,r,mfe,mae,r15,r60,t from setups "
                       "where status='skipped' order by id desc limit ?", (limit,)).fetchall()
    con.close()
    out = []
    for sid, sym, side, why, sh, oc, r, mfe, mae, r15, r60, t in rows:
        w = watching.get(sid)
        if w:
            r, mfe, mae, r15, r60 = w['r_now'], w['mfe'], w['mae'], w['r15'], w['r60']
        out.append(dict(symbol=sym, side=side, reason=why, state=sh, r=r, mfe=mfe, mae=mae, r15=r15, r60=r60, t=t))
    return out

def marks(sym, limit=40):
    con = _db()
    rows = con.execute("select side,entry,t,t_end,outcome,reason,tp,stop from setups "
                       "where symbol=? and status='skipped' order by id desc limit ?", (sym, limit)).fetchall()
    con.close()
    return [{'shadow': True, 'side': s, 'entry': e, 'open_t': t, 'close_t': te, 'outcome': oc, 'reason': why,
             'exit': tp if oc == 'win' else stop if oc == 'loss' else None} for s, e, t, te, oc, why, tp, stop in rows]
