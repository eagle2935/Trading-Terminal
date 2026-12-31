import requests
from config import BASE, SYMBOL


def get_usd_eur_rate():
    """Return the latest EUR per USD rate; fail closed rather than inventing a conversion."""
    r = requests.get('https://api.frankfurter.app/latest', params={'from': 'USD', 'to': 'EUR'}, timeout=8)
    r.raise_for_status()
    rate = float(r.json()['rates']['EUR'])
    if not 0 < rate < 2:
        raise ValueError('invalid USD/EUR rate')
    return {'rate': rate, 'as_of': r.json().get('date'), 'source': 'Frankfurter'}

def get_candles(interval='15m', limit=500, symbol=SYMBOL):
    r = requests.get(BASE + '/fapi/v1/klines',
                     params={'symbol': symbol, 'interval': interval, 'limit': limit},
                     timeout=10)
    r.raise_for_status()
    out = []
    for k in r.json():
        out.append({'t': k[0], 'o': float(k[1]), 'h': float(k[2]),
                    'l': float(k[3]), 'c': float(k[4]), 'v': float(k[5])})
    return out

def get_orderbook(limit=20, symbol=SYMBOL):
    r = requests.get(BASE + '/fapi/v1/depth',
                     params={'symbol': symbol, 'limit': limit}, timeout=10)
    r.raise_for_status()
    d = r.json()
    bids = [(float(p), float(q)) for p, q in d['bids']]
    asks = [(float(p), float(q)) for p, q in d['asks']]
    return bids, asks

def get_recent_trades(limit=50, symbol=SYMBOL):
    r = requests.get(BASE + '/fapi/v1/trades',
                     params={'symbol': symbol, 'limit': limit}, timeout=10)
    r.raise_for_status()
    return [{'p': float(t['price']), 'q': float(t['qty']),
             'buyer_maker': t['isBuyerMaker'], 't': t['time']} for t in r.json()]

import config as C

def _cmc(path, params=None):
    # routine data: keyless API, never spends credits even when a key exists
    r = requests.get('https://pro-api.coinmarketcap.com/public-api' + path, params=params, timeout=15)
    r.raise_for_status()
    return r.json()['data']

import json, os, time
CRED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cmc_credits.json')
_cred = None

def credits():
    global _cred
    if _cred is None:
        try: _cred = json.load(open(CRED_FILE))
        except Exception: _cred = {'used': 0, 'calls': 0}
    return {'used': _cred['used'], 'calls': _cred['calls'], 'budget': C.CMC_CREDIT_BUDGET, 'has_key': bool(C.CMC_API_KEY)}

def _paid(path, params=None):
    """call that costs credits: needs the key, stops at the budget, counts what CoinMarketCap says it charged"""
    if not C.CMC_API_KEY:
        raise RuntimeError('no CMC key yet: paste it in the Liquidations card')
    if credits()['used'] >= C.CMC_CREDIT_BUDGET:
        raise RuntimeError('credit budget reached (%d)' % C.CMC_CREDIT_BUDGET)
    r = requests.get('https://pro-api.coinmarketcap.com' + path, params=params,
                     headers={'X-CMC_PRO_API_KEY': C.CMC_API_KEY}, timeout=15)
    try: j = r.json()
    except Exception: j = {}
    st = j.get('status') or {}
    if r.status_code != 200:
        raise RuntimeError(st.get('error_message') or 'HTTP %d' % r.status_code)
    cc = st.get('credit_count')
    _cred['used'] += cc if isinstance(cc, int) and cc > 0 else 1
    _cred['calls'] += 1
    json.dump(_cred, open(CRED_FILE, 'w'))
    return j['data']

def get_liquidations():
    """market-wide futures liquidations (1 credit): long vs short, rolling 1h / 4h / 24h, in USD"""
    q = _paid('/v5/derivatives/liquidations/quotes/latest')['quotes'][0]
    out = {'t': time.time()}
    for w in ('1', '4', '24'):
        out['l' + w], out['s' + w] = q.get('long_liquidations_%sh' % w) or 0, q.get('short_liquidations_%sh' % w) or 0
        out['t' + w] = q.get('total_liquidations_%sh' % w) or (out['l' + w] + out['s' + w])
    out['bias'] = (out['l1'] - out['s1']) / out['t1'] if out['t1'] else 0      # +1 = only longs liquidated
    out['spike'] = out['t1'] / (out['t24'] / 24) if out['t24'] else 1          # 1h size versus the 24h average hour
    return out

def _num(d, keys):
    if isinstance(d, list) and d:
        d = d[0]
    if isinstance(d, dict):
        for k in keys:
            if isinstance(d.get(k), (int, float)):
                return d[k]
    return None

def _items(x):
    if isinstance(x, dict):
        if 'symbol' in x and 'quote' in x:
            yield x; return
        for v in x.values():
            yield from _items(v)
    elif isinstance(x, list):
        for v in x:
            yield from _items(v)

def _usd(q):
    if isinstance(q, dict):
        return q.get('USD') or (next(iter(q.values())) if q else {})
    if isinstance(q, list):
        for e in q:
            if isinstance(e, dict) and 'USD' in (e.get('symbol'), e.get('name'), e.get('currency')):
                return e
        return q[0] if q else {}
    return {}

def _cg_global():
    g = requests.get('https://api.coingecko.com/api/v3/global', timeout=10).json()['data']
    return dict(mcap=g['total_market_cap']['usd'], mcap_chg=g['market_cap_change_percentage_24h_usd'],
                vol=g['total_volume']['usd'], btc_dom=g['market_cap_percentage']['btc'],
                eth_dom=g['market_cap_percentage'].get('eth'))

def get_context():
    out, errs = {}, []
    try:
        g = _cmc('/v1/global-metrics/quotes/latest'); q = g['quote']['USD']
        out.update(mcap=q['total_market_cap'], mcap_chg=q.get('total_market_cap_yesterday_percentage_change'),
                   vol=q.get('total_volume_24h'), btc_dom=g.get('btc_dominance'), eth_dom=g.get('eth_dominance'),
                   src='CoinMarketCap')
    except Exception:
        errs.append('CMC global'); out.update(_cg_global()); out['src'] = 'CoinGecko'
    try:
        fg = _cmc('/v3/fear-and-greed/latest')
        out.update(fng=int(float(fg['value'])), fng_text=fg.get('value_classification', ''))
    except Exception:
        errs.append('CMC fear&greed')
        fg = requests.get('https://api.alternative.me/fng/', timeout=10).json()['data'][0]
        out.update(fng=int(fg['value']), fng_text=fg['value_classification'])
    try:
        out['alt'] = _num(_cmc('/v1/altcoin-season-index/latest'), ('altcoin_index', 'value', 'index', 'altcoin_season_index'))
    except Exception:
        errs.append('CMC altcoin season')
    out['errs'] = errs
    return out

def get_coin_stats(bases):
    best = {}
    try:
        d = _cmc('/v3/cryptocurrency/quotes/latest', {'symbol': ','.join(bases), 'convert': 'USD'})
        for it in _items(d):
            u = _usd(it['quote']); rank = it.get('cmc_rank') or it.get('rank') or 10 ** 9
            sym = str(it['symbol']).upper()
            if sym in bases and (sym not in best or rank < best[sym][0]):
                best[sym] = (rank, {'rank': None if rank == 10 ** 9 else rank, 'mcap': u.get('market_cap'),
                                    'vol': u.get('volume_24h'), 'ch1h': u.get('percent_change_1h'),
                                    'ch24h': u.get('percent_change_24h'), 'ch7d': u.get('percent_change_7d'),
                                    'src': 'CoinMarketCap'})
    except Exception:
        pass
    if len(best) < len(bases):      # fill the gaps from CoinGecko
        r = requests.get('https://api.coingecko.com/api/v3/coins/markets',
                         params={'vs_currency': 'usd', 'symbols': ','.join(b.lower() for b in bases), 'per_page': 250,
                                 'price_change_percentage': '1h,24h,7d'}, timeout=15)
        r.raise_for_status()
        cg = {}
        for c in r.json():
            sym = c['symbol'].upper(); rank = c.get('market_cap_rank') or 10 ** 9
            if sym in bases and sym not in best and (sym not in cg or rank < cg[sym][0]):
                cg[sym] = (rank, {'rank': None if rank == 10 ** 9 else rank, 'mcap': c.get('market_cap'),
                                  'vol': c.get('total_volume'), 'ch1h': c.get('price_change_percentage_1h_in_currency'),
                                  'ch24h': c.get('price_change_percentage_24h_in_currency'),
                                  'ch7d': c.get('price_change_percentage_7d_in_currency'), 'src': 'CoinGecko'})
        best.update(cg)
    return {k: v[1] for k, v in best.items()}

def get_trading_symbols():
    r = requests.get(BASE + '/fapi/v1/exchangeInfo', timeout=20)
    r.raise_for_status()
    return {x['symbol'] for x in r.json()['symbols'] if x.get('status') == 'TRADING' and x.get('contractType') == 'PERPETUAL'}

def get_calendar():
    from datetime import datetime, timezone
    import time
    r = requests.get('https://nfs.faireconomy.media/ff_calendar_thisweek.json', timeout=15)
    r.raise_for_status()
    out = []
    for e in r.json():
        try:
            dt = datetime.fromisoformat(e['date'].replace('Z', '+00:00'))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            out.append({'title': e['title'], 'country': e['country'], 'currency': e.get('currency', ''),
                        'impact': e.get('impact', 'Low'), 'dt': dt.astimezone(timezone.utc).isoformat(),
                        'forecast': e.get('forecast') or '', 'previous': e.get('previous') or '',
                        'actual': e.get('actual') or '', 'status': 'Released' if e.get('actual') else 'Upcoming',
                        'source': 'Forex Factory calendar feed', 'updated_at': time.time()})
        except Exception:
            pass
    return out

def get_prices():
    r = requests.get(BASE + '/fapi/v1/ticker/price', timeout=10)
    r.raise_for_status()
    return {x['symbol']: float(x['price']) for x in r.json()}

def get_24h():
    r = requests.get(BASE + '/fapi/v1/ticker/24hr', timeout=15)
    r.raise_for_status()
    return {x['symbol']: float(x['priceChangePercent']) for x in r.json()}

def get_candles_range(symbol, interval, start_ms, end_ms):
    """any amount of history: Binance gives 1500 candles per request, so this pages through them"""
    out, cur = [], start_ms
    while cur < end_ms:
        for attempt in range(4):
            r = requests.get(BASE + '/fapi/v1/klines', params={'symbol': symbol, 'interval': interval, 'startTime': cur,
                             'endTime': end_ms, 'limit': 1500}, timeout=20)
            if r.status_code in (418, 429):
                time.sleep(5 * (attempt + 1)); continue
            r.raise_for_status(); break
        rows = r.json()
        if not rows:
            break
        out += [{'t': k[0], 'o': float(k[1]), 'h': float(k[2]), 'l': float(k[3]), 'c': float(k[4]), 'v': float(k[5])} for k in rows]
        cur = rows[-1][0] + 1
        if len(rows) < 1500:
            break
        time.sleep(0.15)
    return out


def get_funding_rates(symbol, start_ms, end_ms):
    """Fetch Binance USD-M perpetual funding settlements for a historical interval."""
    out, cursor = [], int(start_ms)
    while cursor <= int(end_ms):
        r = requests.get(BASE + '/fapi/v1/fundingRate',
                         params={'symbol': symbol, 'startTime': cursor, 'endTime': int(end_ms), 'limit': 1000}, timeout=20)
        r.raise_for_status()
        rows = r.json()
        if not rows:
            break
        out.extend({'t': int(x['fundingTime']), 'rate': float(x['fundingRate'])} for x in rows)
        next_cursor = int(rows[-1]['fundingTime']) + 1
        if next_cursor <= cursor or len(rows) < 1000:
            break
        cursor = next_cursor
        time.sleep(0.12)
    return out
