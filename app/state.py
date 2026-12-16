"""Server-side scope validation and single-use requests for the Streamlit session."""
from hashlib import sha256
import json
from pathlib import Path

PAGES = ('Overview', 'Risk queue', 'Sellers', 'Copilot', 'Performance')
ACTIONS = ('details', 'brief', 'policy', 'draft', 'order', 'trend', 'capacity', 'summary')
REPORT = Path(__file__).resolve().parents[1] / 'reports/evaluation.json'
REPORT_HASH = '3296ed0d9d5fd3391003b4c400143ee55ba80a56ce9beca08e75cbebc01ef4bd'


def evaluation():
    try:
        raw = REPORT.read_bytes()
    except OSError:
        return None
    if sha256(raw).hexdigest() != REPORT_HASH:
        return None
    scores = json.loads(raw)
    return {cfg: scores[cfg]['all'] for cfg in 'ABCD'}


def build(client, session, message, *, synthetic_only=False):
    """Never send display labels, prior answers or retrospective results to a tool."""
    runs = client.runs()
    if synthetic_only and any(r['source'] != 'synthetic' or r['run_id'] != 'demo' for r in runs):
        session.clear()
        return {'error': 'Expected the synthetic demo API. Check API_PORT and restart the demo.'}
    if not runs:
        session.clear()
        return {'error': 'No runs available. Load a morning snapshot and retry.'}
    previous = session.get('scope', {})
    request = message if message.get('origin') == previous else {}
    changes = request.get('changes', {})
    run = next((r for r in runs if r['run_id'] == changes.get('run_id', previous.get('run_id'))), runs[0])
    mornings = client.mornings(run['run_id'])
    if not mornings:
        session.clear()
        return {'error': 'No mornings are available for this run.'}
    dates = sorted(m['cutoff'] for m in mornings)
    default = '2018-05-01T09:00:00'
    cutoff = changes.get('cutoff', previous.get('cutoff'))
    if cutoff not in dates or previous.get('run_id') != run['run_id']:
        cutoff = default if default in dates else dates[0]
    capacity = changes.get('capacity', previous.get('capacity', 100))
    strategy = changes.get('strategy', previous.get('strategy', 'deadline'))
    if type(capacity) is not int or not 1 <= capacity <= 500 or strategy not in ('deadline', 'milestone'):
        raise ValueError('Invalid selection')
    scope = dict(run_id=run['run_id'], cutoff=cutoff, capacity=capacity, strategy=strategy)
    snapshot = client.snapshot(scope)
    # A replacement dataset must invalidate evidence even when the visible scope matches.
    signature = sha256(json.dumps([run, snapshot], sort_keys=True).encode()).hexdigest()
    reset = scope != previous or signature != session.get('signature')
    if reset:
        session.update(scope=scope, signature=signature, answers={}, history=[])
    ui = request.get('ui', {})
    rank = ui.get('rank')
    valid_rank = type(rank) is int and 1 <= rank <= len(snapshot['orders'])
    if reset or not valid_rank:
        rank = 1
    page = ui.get('page', 'Overview')
    if page not in PAGES and page != 'Order':
        page = 'Overview'
    if reset and page == 'Order':
        page = 'Risk queue'
    earlier_dates = [d[:10] for d in dates if d < cutoff and d[10:] == cutoff[10:]]
    earlier = ui.get('earlier')
    if earlier not in earlier_dates or reset:
        earlier = earlier_dates[-1] if earlier_dates else None
    kind = request.get('action')
    if kind in ACTIONS and not reset and (valid_rank or kind in ('brief', 'summary', 'capacity')):
        result = client.action(scope, kind, rank=rank, earlier=earlier)
        if kind in ('brief', 'details', 'policy'):
            session['answers'][kind] = dict(rank=rank, earlier=earlier, result=result)
        if page == 'Copilot' and kind != 'details':
            session['history'] = [dict(kind=kind, rank=rank, result=result), *session['history'][:9]]
    return dict(**snapshot, scope=scope, runs=[r['run_id'] for r in runs], dates=dates,
                source='Synthetic demo' if run['source'] == 'synthetic' else 'Historical replay',
                earlierDates=earlier_dates, evaluation=evaluation(), pages=PAGES,
                ui=dict(page=page, rank=rank, earlier=earlier, terminal=bool(ui.get('terminal'))),
                history=session['history'], answers=session['answers'], signature=signature)
