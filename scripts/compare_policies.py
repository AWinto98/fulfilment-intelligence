"""Run from the repository root with PYTHONPATH=src."""
from statistics import median
from time import perf_counter_ns

from fulfilment.retrieval.search import Index
from fulfilment.retrieval.transitions import evaluate_transitions, transitions
from fulfilment.retrieval.comparison import (
    MODES, answer, calibrate, cases, label, load_replay, measure, retriever,
)


def main():
    replay = load_replay()
    questions = cases()
    builds = []
    for _ in range(100):
        start = perf_counter_ns()
        Index(replay.sections)
        builds.append(perf_counter_ns() - start)
    print(f"Phase 9 shared index median {median(builds)/1000:.2f} us")
    for mode in MODES:
        retrieve = retriever(mode, replay)
        threshold = calibrate(replay, mode) if mode in ("dense", "graph") else .4
        print(f"\n{mode} threshold {threshold:.2f}")
        durations, totals = [], []
        for group in ("direct", "linked", "none"):
            results = []
            for i, case in enumerate(questions, 1):
                if case.group != group:
                    continue
                hits = retrieve(case.question, case.day)
                text = answer(hits, case.day, replay.sections)
                result = measure(case, hits, text, replay.sections)
                if not result[1]:
                    print(i, [label(s) for s in hits])
                results.append(result)
            complete, exact, supported, cited = map(sum, zip(*results))
            print(group, len(results), "complete", complete if group != "none" else "-",
                  "exact", exact, "supported", f"{supported}/{cited}")
        covered, correct = evaluate_transitions(retrieve, replay.sections)
        print("supplemental transitions", len(transitions()), "both", covered, "correct", correct)
        for _ in range(50):
            for case in questions:
                start = perf_counter_ns()
                hits = retrieve(case.question, case.day)
                ranked = perf_counter_ns()
                answer(hits, case.day, replay.sections)
                totals.append((perf_counter_ns() - start) / 1000)
                durations.append((ranked - start) / 1000)
        print(f"Warm retrieval only (dense/graph replay) median {median(durations):.2f} us, "
              f"p95 {sorted(durations)[int(.95 * len(durations))-1]:.2f} us")

        print(f"Through answer (dense/graph replay) median {median(totals):.2f} us, "
              f"p95 {sorted(totals)[int(.95 * len(totals))-1]:.2f} us")

    # Post-hoc comparisons separate threshold choice from score propagation.
    same = sum(replay.search(c.question, c.day, "dense", -1) ==
               replay.search(c.question, c.day, "graph", -1) for c in questions)
    print(f"Identical full rankings {same}/{len(questions)}")
    print("control mode setting group complete exact relevant cited")
    for mode in ("dense", "graph"):
        for setting in (0.50, 0.54, "first", "pair"):
            for group in ("direct", "linked", "none"):
                results = []
                for case in questions:
                    if case.group != group:
                        continue
                    if setting in ("first", "pair"):
                        hits = replay.search(case.question, case.day, mode, -1)
                        hits = hits[:1 if setting == "first" else 2]
                    else:
                        hits = replay.search(case.question, case.day, mode, setting)
                    text = answer(hits, case.day, replay.sections)
                    results.append(measure(case, hits, text, replay.sections))
                print("control", mode, setting, group, *map(sum, zip(*results)))


if __name__ == "__main__":
    main()
