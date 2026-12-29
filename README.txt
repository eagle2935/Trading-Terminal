Trading terminal - live dashboard (PAPER mode only, no real orders)

1. Double-click run.bat   (installs requests, starts the dashboard, opens the browser)
   or in cmd:  pip install -r requirements.txt   then   python app.py
2. Browser page: http://127.0.0.1:8000  (updates every 1.5 seconds)
3. Close the cmd window to stop.

STRATEGY (scalp)
- 15m = levels and confirmation only: the support/resistance channels (your SRchannel settings) on 15m.
- Entry = a CLOSED 1m or 5m candle with a small body and a big wick that touches a 15m support (long, wick down)
  or resistance (short, wick up). The trade is placed within seconds of that candle closing. No waiting for more candles.
- Stop sits just beyond the wick tip. TP = 2x the stop distance. Stop trails behind the last closed 1m/5m candle after +1R. Paper fills include configurable spread and slippage estimates.
- Protections (config.py): FEE_PCT (0.05% per side is charged on every paper trade), MIN_STOP_PCT (skips trades whose
  stop is so tight that fees would eat it), MAX_CHASE_R (skips if price already ran), MAX_HOLD_MIN (closes dead trades
  after 45 minutes), news lock, daily loss limit, max 3 positions.
- Candle rules: TRIG_BODY_PCT, TRIG_WICK_PCT, TRIG_TOUCH in config.py.
- scan.py is the old 15m-only scanner and is no longer used by the dashboard.

Chart: drag = move, wheel = zoom, double-click = reset, buttons - + latest.
Price tag on the right axis shows the live price with a countdown to candle close.
Timeframes: 1m 5m 15m 1h 4h 1d.  Coins: 20, click in the left list.
Paper trades: fixed 100 USDT size, PnL in dollars and percent.
Chart markers: blue arrow under the candle = BUY (long entry), orange arrow above the candle = SELL (short entry),
green/red arrow on the exit candle = TP / SL with the PnL.

Market data: CoinMarketCap keyless API (free, no credits used).
If a CoinMarketCap call fails, CoinGecko / alternative.me is used and the page shows which part fell back.

Settings: config.py (SYMBOLS, TRADE_SIZE_USD, wick rule, SR numbers, news lock, max positions).
Paper trades are saved in trades.db (SQLite). Open paper positions are persisted and restored after restart. Existing closed trades are preserved.
The daily loss lock includes realized PnL today plus the latest marked unrealized PnL on open paper positions.
Paper execution assumptions: FEE_PCT is charged per side; PAPER_SPREAD_BPS is the estimated full spread and
PAPER_SLIPPAGE_BPS is adverse slippage per fill. These are estimates, not exchange-specific measured fills.
Coins that are not trading on Binance futures are skipped at start.

MEMORY (learning)
- Every setup is saved with its context (trend, RSI, MACD, volume, stop size, hour, fear and greed, coin).
- Setups the terminal skips (news, max positions, daily loss, memory) are watched with live prices until they
  would have hit TP or SL. The chart shows a gray "skip" arrow and later "would TP" / "would SL".
- After 30 finished setups the memory gives every new setup a win-chance estimate and skips those under 40%.
  Skipped-by-memory setups are watched too, so you can see if the filter was right (good skips vs missed wins).
- Teach it faster from history (once, a few minutes):  double-click backfill.bat  (or: python backfill.py)
- Settings in config.py: MEMORY_MIN_SAMPLES, MIN_WIN_PROB, SHADOW_HOURS.

CMC CREDITS (your key)
- Put the key in the .env file:  CMC_API_KEY=your_key   (never paste it into chats or share the folder with it inside).
- Routine data (fear and greed, market cap, coin ranks) always uses the free keyless API, so it never spends credits.
- Credits are spent only on the liquidations reading (1 credit each): every LIQ_POLL_MIN minutes (default 60) and when
  you press "refresh now". The app stops at CMC_CREDIT_BUDGET (default 150 of your 200) and shows the count.
- Every setup is saved with the liquidation context, so the memory learns if longs-wiped-out or shorts-squeezed
  hours work better or worse for your strategy.

KEYS
- Easiest: paste the CMC key into the box in the Liquidations card on the dashboard. It saves itself into .env.
- The .env file is created on the first run and is NOT inside the zip, so updating never erases your keys.
- Important: after updating, run backfill.bat once again. The old memory was learned from the old 15m strategy.

BACKTEST
- Dashboard: the Backtest card (pick days, RR, minimum stop, fee, trailing stop, press run). Or double-click backtest.bat
  (or: python backtest.py 14 MIN_RR=1.5 TRIG_WICK_PCT=0.6 to try other settings from config.py).
- It downloads 1m, 5m and 15m history from Binance (saved in the cache folder, reused for the rest of the day),
  replays the same trigger, stop, target, trailing stop, time stop and fees, then shows win rate, net PnL after fees,
  profit factor, drawdown, the equity curve, and results by coin, timeframe, side, hour and exit reason.
- Fills are simulated: entry on the NEXT candle's open with spread/slippage, stop checked before target when both are touched in one candle,
  15m levels refreshed every hour. News lock and the memory filter are not replayed (no history for them).
- Results: backtest_result.json. The first run for 14 days can take several minutes.


REPAIR NOTES
- This terminal is paper-only. PAPER_MODE must remain True; the app refuses to start or open a paper position if the safety flag is disabled.
- Open paper positions are stored in the additive open_positions SQLite table and restored at startup.
- Backfill no longer clears historical rows. A stable history key prevents duplicate imports on repeat runs.
- Live scanner excludes the currently-forming 15m candle from support/resistance and indicator context.
- When the public price feed is stale for more than 10 seconds, new entries and price-based position management are paused until fresh prices return.
- .gitignore excludes local databases, cache and generated reports. If any of these were already committed, Git will continue tracking them until they are explicitly untracked; back up local data before changing tracking.
- Funding is not yet included in simulated PnL: the public endpoint's last settled funding rate is not a guaranteed rate for the next settlement. Funding remains a known modelling limitation rather than an invented assumption.
