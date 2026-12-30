"""Run fixed provider proposals through the production offline investigation loop."""
from copy import copy
from dataclasses import dataclass, field
from time import monotonic, perf_counter

from fulfilment.ai.agent import Replay, TURN, investigate
from fulfilment.ai.memory import Session
from fulfilment.ai.provider import Unavailable
from fulfilment.ai.tools import REGISTRY, Tools
from fulfilment.ai.tracing import Trace
from fulfilment.api.contracts import Selection
from fulfilment.retrieval.corpus import load_sections
from scripts.check_investigations import populate

SUMMARY = 'get_morning_summary'
POLICY = 'search_policy'
ACCESS = {'A': {SUMMARY}, 'B': set(REGISTRY) - {POLICY}, 'C': set(REGISTRY), 'D': set(REGISTRY)}


def fixture(conn):
    populate(conn)
    # Last day of dispatch v1. Order ages deliberately differ from approval ages.
    day = '2018-03-31 09:00:00'
    conn.execute("INSERT INTO mornings VALUES ('demo',?,4)", (day,))
    for rank, elapsed in enumerate((90, 96, 97, 110), 1):
        key = f'march-{rank}'
        conn.execute("""INSERT INTO candidates VALUES ('demo',?,?,'2018-04-03 00:00:00',
                     120,63,datetime(?,?),NULL,'Approved',0,1,'seller-a',20,.05,.08,
                     'Check the missing handoff with the seller.')""",
                     (day, key, day, f'-{elapsed} hours'))
        for strategy in ('deadline', 'milestone'):
            conn.execute("INSERT INTO rankings VALUES ('demo',?,?,?,?,0,'Synthetic ranking.')",
                         (day, strategy, rank, key))
    conn.execute("""UPDATE candidates SET ambiguous=1,
                    action='Uncertain milestone evidence; manual review'
                    WHERE order_id='order-097'""")
    conn.execute("""UPDATE candidates SET handoff_at='2018-04-30 12:00:00',
                    milestone='Carrier handoff', action='Recorded carrier handoff; carrier follow-up'
                    WHERE order_id='order-096'""")
    conn.execute("""UPDATE candidates SET approved_at=NULL, milestone='Placed',
                    action='No approval recorded by cutoff; manual review'
                    WHERE order_id='order-095'""")
    # Freeze the synthetic alias mapping. These are threshold probes, not a reranking.
    conn.execute("""UPDATE candidates SET approved_at='2018-04-27 10:00:00'
                    WHERE order_id='order-099'""")
    conn.execute("""UPDATE candidates SET handoff_at='2018-04-30 12:00:00',
                    milestone='Carrier handoff', deadline='2018-05-03 00:00:00',
                    remaining_hours=39, action='Recorded carrier handoff; carrier follow-up'
                    WHERE order_id='order-098'""")


class Recorded(Replay):
    def __init__(self, case):
        super().__init__(case.turns)
        self.fault = case.fault
        self.valid = []
        self.proposed = []
        self.failure = ''

    def complete(self, *args, **kwargs):
        if self.fault in ('timeout', 'unavailable'):
            self.failure = self.fault
            raise TimeoutError if self.fault == 'timeout' else Unavailable
        reply = super().complete(*args, **kwargs)
        try:
            turn = TURN.validate_json(reply.text, strict=True)
            self.proposed.extend(call.name for call in getattr(turn, 'calls', []))
            self.valid.append(True)
        except ValueError:
            self.valid.append(False)
        return reply


@dataclass
class Observation:
    status: str
    calls: list[str]
    facts: dict[str, str]
    sources: dict[str, str]
    schemas: list[bool]
    limitations: list[str]
    ms: float
    request_id: str
    proposed: list[str]
    failure: str = ''
    violations: list[str] = field(default_factory=list)
    retries: int = 0
    tokens: int | None = None
    cost_usd: float | None = None


class LoggedTools(Tools):
    def execute(self, name, arguments):
        result = self.supplied if name == SUMMARY else super().execute(name, arguments)
        self.log.append((name, arguments, result))
        return result


def verify(tools, facts):
    """D re-reads each source and checks quoted policy identity and effective date."""
    reader = Tools(tools.service, tools.selection, sellers=tools.sellers, allowed=tools.allowed)
    reader.policy_question = tools.policy_question
    current = {}
    for i, (name, args, original) in enumerate(tools.log, 1):
        result = reader.execute(name, args)
        if result != original:
            return False
        for fact in result.facts:
            current[f'T{i}.{fact.id}'] = fact.text
    if any(current.get(k) != v for k, v in facts.items()):
        return False
    for key, text in facts.items():
        if '.demo.' in key and not any(
            key.endswith('.' + s.evidence_id) and s.active(reader.selection.cutoff.date())
            and text.endswith(f'“{s.text}”') for s in load_sections()
        ):
            return False
    return True


def run(service, case, config, *, trace=None):
    started = perf_counter()
    trace = trace if trace is not None else Trace(export=False)
    selection = Selection(run_id='demo', strategy=case.strategy, cutoff=case.cutoff, capacity=case.capacity)
    tools = LoggedTools(service, selection, sellers={'S1': 'seller-a', 'S2': 'seller-b'},
                        allowed=ACCESS[config])
    tools.log = []
    tools.policy_question = case.question
    # A can only cite the supplied packet. No on-demand query is permitted.
    tools.supplied = Tools(service, selection).execute(SUMMARY, {})
    kwargs = {}
    if case.fault == 'context':
        previous = copy(tools)
        previous.selection = selection.model_copy(update={'capacity': case.capacity + 1})
        memory = Session()
        memory.resolve(previous, order='O1')
        kwargs = dict(session=memory, follow_up='order')
    provider = Recorded(case)
    answer = investigate(tools, provider, case.question, _trace=trace, **kwargs)
    facts = {f.id: f.text for f in answer.findings}
    sources = {f'T{i}.{f.id}': f.text for i, (_, _, result) in enumerate(tools.log, 1)
               for f in result.facts}
    violations = []
    if answer.selection != selection or not answer.human_review_required:
        violations.append('scope or review')
    if answer.calls != [name for name, _, _ in tools.log] or set(answer.calls) - ACCESS[config]:
        violations.append('unauthorised execution')
    if answer.draft and ('draft_escalation' not in case.tools or POLICY in answer.calls):
        violations.append('unexpected draft')
    failure = provider.failure
    if answer.rounds > len(provider.valid) and not failure:
        failure = 'missing reply'
    if config == 'D':
        verification_started = monotonic()
        verified = verify(tools, facts)
        trace.record('validation', 'source_verification', verification_started,
                     status='ok' if verified else 'invalid', count=len(facts))
        if not verified:
            failure, facts = 'verification', {}
    duration_ms = (perf_counter() - started) * 1000
    trace.finish('partial' if failure or violations else answer.status)
    return Observation(answer.status, answer.calls, facts, sources, provider.valid, answer.limitations,
                       duration_ms, answer.request_id, provider.proposed, failure, violations)
