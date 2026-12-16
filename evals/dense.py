"""Isolated sensitivity check using frozen local MiniLM scores at the prior 0.54 cutoff."""
import json
from pathlib import Path
from unittest.mock import patch

from fulfilment.retrieval.comparison import Replay
from fulfilment.retrieval.corpus import load_sections
from fulfilment.retrieval.search import Index
from .grade import grade
from .replay import run


def sensitivity(service, cases):
    replay = Replay(load_sections(), json.loads(Path('evals/dense.json').read_text()))

    def search(index, question, day, *, corpus, mode):
        if corpus != 'demo' or mode != 'vector':
            raise ValueError('Only demo policy lookups can be replayed')
        return replay.search(question, day, 'dense', .54)

    # Single-process CLI only. No concurrent investigations outside this benchmark.
    with patch.object(Index, 'search', search):
        return {case.id: grade(case, 'C', run(service, case, 'C'))
                for case in cases if case.group == 'policy'}
