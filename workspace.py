import json, math, os, re, sqlite3, time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'trades.db')

def _db():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute('pragma busy_timeout=15000')
    con.execute('create table if not exists workspace_items (id integer primary key autoincrement, kind text not null, title text not null, body text not null default "", event_at real, created_at real not null, updated_at real not null)')
    # Additive calendar fields. Existing journal and reminder rows remain intact.
    cols = {r['name'] for r in con.execute('pragma table_info(workspace_items)')}
    for name, decl in (
        ('priority', "text not null default 'Medium'"), ('completed', 'integer not null default 0'),
        ('symbol', "text not null default ''"), ('trade_id', 'integer'),
        ('setup', "text not null default ''"), ('side', "text not null default ''"),
        ('entry_price', 'real'), ('exit_price', 'real'),
        ('emotions', "text not null default ''"), ('mistakes', "text not null default ''"),
        ('lesson', "text not null default ''"), ('tags', "text not null default ''")
    ):
        if name not in cols:
            con.execute('alter table workspace_items add column %s %s' % (name, decl))
    con.execute('create index if not exists idx_workspace_kind_time on workspace_items(kind,event_at)')
    con.execute('create table if not exists workspace_settings (key text primary key, value text not null, updated_at real not null)')
    return con

def _item(r):
    d = dict(r)
    d['event_at'] = d.get('event_at')
    return d

def get_workspace():
    con = _db()
    journal = [_item(r) for r in con.execute("select * from workspace_items where kind='journal' order by updated_at desc limit 500")]
    events = [_item(r) for r in con.execute("select * from workspace_items where kind='event' order by event_at asc limit 500")]
    settings = {r['key']: r['value'] for r in con.execute('select key,value from workspace_settings')}
    trades = [dict(r) for r in con.execute("select id,coalesce(symbol,'ENAUSDT') symbol,side,entry,exit,qty,pnl,reason,open_t,close_t from trades order by close_t desc")]
    con.close()
    return {'journal': journal, 'events': events, 'settings': settings, 'trades': trades}

def save_item(kind, title, body='', event_at=None, item_id=None, priority='Medium', symbol='', journal=None):
    if kind not in ('journal', 'event'):
        raise ValueError('unsupported item type')
    title = str(title or '').strip()[:160]
    body = str(body or '').strip()[:10000]
    if not title:
        raise ValueError('title is required')
    if kind == 'event':
        try: event_at = float(event_at)
        except (TypeError, ValueError): raise ValueError('valid event date is required')
        if not math.isfinite(event_at) or event_at <= 0: raise ValueError('valid event date is required')
        if event_at > time.time() + 10 * 365 * 86400: raise ValueError('event date is too far in the future')
        priority = str(priority or 'Medium').title()
        if priority not in ('High', 'Medium', 'Low'): raise ValueError('priority must be High, Medium or Low')
        symbol = str(symbol or '').strip().upper()[:24]
        if symbol and not re.fullmatch(r'[A-Z0-9]{2,20}', symbol): raise ValueError('invalid trading symbol')
        body = str(body or '').strip()[:10000]
    else:
        event_at = None
    journal = journal if isinstance(journal, dict) else {}
    trade_id = journal.get('trade_id')
    if kind == 'journal':
        if trade_id in ('', None, 0, '0'):
            trade_id = None
        else:
            try: trade_id = int(trade_id)
            except (TypeError, ValueError): raise ValueError('invalid linked trade')
        setup = str(journal.get('setup') or '').strip()[:500]
        side = str(journal.get('side') or '').strip().title()
        if side not in ('', 'Long', 'Short'): raise ValueError('side must be Long or Short')
        def optional_price(value, label):
            if value in ('', None): return None
            try: number = float(value)
            except (TypeError, ValueError): raise ValueError(label + ' must be a number')
            if not math.isfinite(number) or number <= 0: raise ValueError(label + ' must be greater than zero')
            return number
        entry_price = optional_price(journal.get('entry_price'), 'Entry price')
        exit_price = optional_price(journal.get('exit_price'), 'Exit price')
        emotions = str(journal.get('emotions') or '').strip()[:500]
        mistakes = str(journal.get('mistakes') or '').strip()[:3000]
        lesson = str(journal.get('lesson') or '').strip()[:3000]
        tags = str(journal.get('tags') or '').strip()[:300]
    else:
        trade_id = setup = side = entry_price = exit_price = emotions = mistakes = lesson = tags = None
    now = time.time()
    con = _db()
    if kind == 'journal' and trade_id is not None:
        exists = con.execute('select 1 from trades where id=?', (trade_id,)).fetchone()
        if not exists:
            con.close(); raise ValueError('linked paper trade was not found')
    if item_id:
        if kind == 'event':
            cur = con.execute('update workspace_items set title=?,body=?,event_at=?,priority=?,symbol=?,updated_at=? where id=? and kind=?',
                              (title, body, event_at, priority, symbol, now, int(item_id), kind))
        else:
            cur = con.execute('update workspace_items set title=?,body=?,trade_id=?,setup=?,side=?,entry_price=?,exit_price=?,emotions=?,mistakes=?,lesson=?,tags=?,updated_at=? where id=? and kind=?',
                              (title, body, trade_id, setup, side, entry_price, exit_price, emotions, mistakes, lesson, tags, now, int(item_id), kind))
        if not cur.rowcount:
            con.close(); raise ValueError('item not found')
        out_id = int(item_id)
    else:
        cur = con.execute('insert into workspace_items(kind,title,body,event_at,created_at,updated_at,priority,symbol,trade_id,setup,side,entry_price,exit_price,emotions,mistakes,lesson,tags) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                          (kind,title,body,event_at,now,now,priority if kind == 'event' else 'Medium',symbol if kind == 'event' else '',
                           trade_id,setup or '',side or '',entry_price,exit_price,emotions or '',mistakes or '',lesson or '',tags or ''))
        out_id = cur.lastrowid
    con.commit(); con.close()
    return out_id

def complete_item(item_id, completed=True):
    try: item_id = int(item_id)
    except (TypeError, ValueError): raise ValueError('valid reminder id is required')
    if not isinstance(completed, bool): raise ValueError('completed must be true or false')
    con = _db()
    cur = con.execute("update workspace_items set completed=?,updated_at=? where id=? and kind='event'", (1 if completed else 0, time.time(), item_id))
    con.commit(); con.close()
    if not cur.rowcount: raise ValueError('reminder not found')
    return True

def delete_item(kind, item_id):
    if kind not in ('journal','event'): raise ValueError('unsupported item type')
    con = _db()
    cur = con.execute('delete from workspace_items where id=? and kind=?',(int(item_id),kind))
    con.commit(); con.close()
    if not cur.rowcount: raise ValueError('item not found')
    return True

def save_settings(values):
    allowed = {'timezone','currency','date_format','refresh_seconds'}
    if not isinstance(values, dict): raise ValueError('settings must be an object')
    clean = {}
    for k,v in values.items():
        if k not in allowed: continue
        v = str(v).strip()[:80]
        if k == 'timezone':
            if v != 'local':
                try: ZoneInfo(v)
                except (ZoneInfoNotFoundError, ValueError): raise ValueError('invalid timezone')
        if k == 'currency' and v not in ('USD','USDT','EUR'): raise ValueError('unsupported currency')
        if k == 'date_format' and v not in ('local','iso'): raise ValueError('unsupported date format')
        if k == 'refresh_seconds':
            try: n = int(v)
            except ValueError: raise ValueError('refresh interval must be a number')
            if n < 1 or n > 10: raise ValueError('refresh interval must be between 1 and 10 seconds')
            v = str(n)
        clean[k] = v
    con = _db()
    now = time.time()
    for k,v in clean.items():
        con.execute('insert into workspace_settings(key,value,updated_at) values(?,?,?) on conflict(key) do update set value=excluded.value,updated_at=excluded.updated_at',(k,v,now))
    con.commit(); con.close()
    return clean
