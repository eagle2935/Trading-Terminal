import os

SYMBOL = 'ENAUSDT'
BASE = 'https://fapi.binance.com'

# Strategy settings, change here
WICK_TO_BODY = 2.0      # lower/upper wick must be at least 2x body
SMALL_BODY_PCT = 0.5    # body must be small versus candle range (fraction)
MIN_RR = 2.0            # TP at least 2x stop distance
TOUCH_PCT = 0.003       # price within 0.3 percent of an S/R channel counts as touching

# SR channel settings, same as your TradingView chart
PIVOT_PERIOD = 15
CHANNEL_W_PCT = 1
MIN_STRENGTH = 1
MAX_SR = 10
LOOKBACK = 290

# Safety
PAPER_MODE = True       # hard safety lock: this project supports paper trading only
MAX_DAILY_LOSS_PCT = 3.0

# Keys are read from the .env file next to this file (works from any folder), never written in code
ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')

def load_env(path=None):
    path = path or ENV_PATH
    if not os.path.exists(path):      # first run: create it, so an update never overwrites your keys
        open(path, 'w', encoding='utf-8').write('BINANCE_API_KEY=\nBINANCE_API_SECRET=\nCMC_API_KEY=\n')
        return
    for line in open(path, encoding='utf-8-sig'):     # utf-8-sig: Notepad's hidden BOM is ignored
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ[k.strip()] = v.strip().strip('"\'')

def save_env(name, value):
    lines = open(ENV_PATH, encoding='utf-8-sig').read().splitlines() if os.path.exists(ENV_PATH) else []
    out, done = [], False
    for ln in lines:
        if ln.split('=', 1)[0].strip() == name:
            out.append(name + '=' + value); done = True
        else:
            out.append(ln)
    if not done:
        out.append(name + '=' + value)
    open(ENV_PATH, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
    os.environ[name] = value

load_env()
API_KEY = os.environ.get('BINANCE_API_KEY', '')
API_SECRET = os.environ.get('BINANCE_API_SECRET', '')

# Dashboard / paper trading
PORT = 8000
PAPER_BALANCE = 1000.0      # fake money
RISK_PCT = 1.0              # risk per paper trade, percent of balance
MAX_NOTIONAL_X = 5          # position size cap, x balance
NEWS_LOCK_MIN = 30          # no new entry this many minutes before high-impact news
NEWS_CURRENCIES = ('USD',)

# Coins and timeframes (edit freely; use Binance futures symbols)
SYMBOLS = ['ENAUSDT', 'BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'XRPUSDT', 'BNBUSDT', 'DOGEUSDT', 'ADAUSDT',
           'AVAXUSDT', 'LINKUSDT', 'SUIUSDT', 'WLDUSDT', 'ARBUSDT', 'OPUSDT', 'NEARUSDT',
           'SANDUSDT', 'CRVUSDT', 'JTOUSDT', 'SYNUSDT', 'ZAMAUSDT',
           'POWERUSDT', 'ONDOUSDT', 'BANUSDT', 'LABUSDT', 'FARTCOINUSDT',
           'PENGUUSDT', 'WIFUSDT', 'TAOUSDT']
TIMEFRAMES = ['1m', '5m', '15m', '1h', '4h', '1d']
MAX_POSITIONS = 3           # max paper trades open at the same time

TRADE_SIZE_USD = 100        # every paper trade uses 100 USDT of position size, PnL is shown in dollars
CMC_API_KEY = os.environ.get('CMC_API_KEY', '')   # optional; CoinMarketCap keyless API is used when empty

# Memory / learning
MEMORY_MIN_SAMPLES = 30     # memory starts filtering only after this many finished setups
MIN_WIN_PROB = 0.40         # skip a setup when memory thinks win chance is below this (2R target breaks even near 33%)
SHADOW_HOURS = 12           # how long the terminal keeps watching a skipped setup
MEMORY_K = 10               # smoothing: higher = trusts small samples less

# CoinMarketCap credits (key goes in .env as CMC_API_KEY). Routine data uses the free keyless API;
# credits are spent only on the liquidations reading.
CMC_CREDIT_BUDGET = 150     # the app stops spending after this many credits (keeps a reserve of your 200)
LIQ_POLL_MIN = 60           # liquidation reading every N minutes, 1 credit each. 0 = only when you press the button

# Scalp entries: 15m gives the levels (support/resistance channels), the trigger candle is on 1m / 5m
TRIGGER_TFS = ['1m', '5m']
TRIGGER_DELAY_S = 1.5       # seconds to wait after a candle closes before reading it
TRIG_BODY_PCT = 0.35        # body at most 35% of the candle range = small body
TRIG_WICK_PCT = 0.55        # the big wick is at least 55% of the range
TRIG_TOUCH = 0.001          # candle must reach a 15m channel (0.1% tolerance)
MIN_RANGE_PCT = 0.08        # ignore dead candles smaller than this (percent of price)
STOP_BUFFER_PCT = 0.03      # stop sits this far beyond the wick tip
MIN_STOP_PCT = 0.15         # skip trades whose stop is tighter than this (fees would eat it)
MAX_CHASE_R = 0.5           # skip if price already ran more than this fraction of the stop distance
MAX_HOLD_MIN = 45           # close a paper trade (and stop watching a skipped one) after this long
FEE_PCT = 0.05              # taker fee per side, charged on every paper trade
PAPER_SPREAD_BPS = 2.0      # estimated full bid/ask spread in basis points; half charged per fill
PAPER_SLIPPAGE_BPS = 1.0    # conservative adverse slippage per fill in basis points
