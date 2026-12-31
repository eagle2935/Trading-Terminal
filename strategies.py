"""Strategy catalogue and selection persistence.

This module deliberately does not alter the live signal engine. The Strategy Center
first provides a safe catalogue and saved selection; execution wiring is a later step.
"""
import json
import os
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, 'runtime', 'strategies.json')
_LOCK = threading.Lock()

_DEFAULTS = [
    {'id': 'baseline_2r', 'name': 'Current Baseline · 2R', 'category': 'Existing strategy',
     'description': 'The current support/resistance plus small-body, large-wick trigger strategy. Preserved as the reference baseline.',
     'risk_model': 'Existing risk controls', 'reward_risk': '2.0R', 'status': 'ready'},
    {'id': 'apex_confluence_2r', 'name': 'APEX CONFLUENCE 2R', 'category': 'Confluence / reversal',
     'description': '15m two-candle opposite-colour, similar-body reversal pattern (20% body tolerance), confirmed at a matching automatically detected three-touch ascending support or descending resistance trendline. Second candle sets direction.',
     'risk_model': 'Existing paper risk controls; stop beyond second candle wick with 0.03% buffer', 'reward_risk': '2.0R', 'status': 'ready'},
    {'id': 'trend_pullback', 'name': 'Trend Pullback', 'category': 'Trend following',
     'description': 'Planned strategy template for pullbacks aligned with higher-timeframe trend and momentum confirmation.',
     'risk_model': 'To be defined', 'reward_risk': 'Not configured', 'status': 'planned'},
    {'id': 'breakout_retest', 'name': 'Breakout & Retest', 'category': 'Breakout',
     'description': 'Planned strategy template for confirmed range breaks followed by a retest and continuation.',
     'risk_model': 'To be defined', 'reward_risk': 'Not configured', 'status': 'planned'},
]

def _read():
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    try:
        with open(PATH, encoding='utf-8') as f:
            state = json.load(f)
        if not isinstance(state, dict):
            raise ValueError('invalid strategy state')
    except (OSError, ValueError, TypeError):
        state = {'selected': 'baseline_2r'}
    state.setdefault('selected', 'baseline_2r')
    return state

def get_state():
    with _LOCK:
        state = _read()
        known = {s['id'] for s in _DEFAULTS}
        if state.get('selected') not in known:
            state['selected'] = 'baseline_2r'
        return {'selected': state['selected'], 'strategies': [dict(s) for s in _DEFAULTS]}

def select_strategy(strategy_id):
    if not isinstance(strategy_id, str):
        raise ValueError('strategy_id is required')
    strategy = next((s for s in _DEFAULTS if s['id'] == strategy_id), None)
    if not strategy or strategy['status'] != 'ready':
        raise ValueError('strategy is not implemented and cannot be selected yet')
    with _LOCK:
        state = _read()
        state['selected'] = strategy_id
        tmp = PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2)
        os.replace(tmp, PATH)
    return strategy_id
