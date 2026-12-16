"""Create a synthetic cosine replay from pinned local model files. No network calls."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from fulfilment.retrieval.corpus import load_sections
from fulfilment.retrieval.transitions import transitions, question
from fulfilment.retrieval.comparison import Replay, answer, calibrate, cases as benchmark_cases

REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
HASHES = {
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--evaluation", action="store_true", help="Encode only the investigation policy cases")
    args = parser.parse_args()
    for name, digest in HASHES.items():
        if sha256((args.directory / name).read_bytes()).hexdigest() != digest:
            parser.error(f"Unexpected {name} checksum")
    tok = Tokenizer.from_file(str(args.directory / "tokenizer.json"))
    tok.no_padding()
    tok.enable_truncation(max_length=256)
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(args.directory / "model.onnx"), options,
                                   providers=["CPUExecutionProvider"])

    def encode(text):
        # One unpadded input per call. Mean-pool every visible token, then normalize.
        item = tok.encode(text)
        inputs = {"input_ids": [item.ids], "attention_mask": [item.attention_mask],
                  "token_type_ids": [item.type_ids]}
        vec = session.run(None, {k: np.asarray(v, dtype=np.int64) for k, v in inputs.items()})[0][0].mean(0)
        return vec / np.linalg.norm(vec)

    root = Path("tests/fixtures")
    dev = json.loads((root / "policy_queries.json").read_text())
    cases = json.loads((root / "policy_benchmark.json").read_text())
    extra = {question(c["age"], c["left"]) for c in transitions()}
    queries = sorted({q for _, q, _ in dev} | {c["question"] for c in cases} | extra)
    if args.evaluation:
        from evals.boundaries import cases as evaluation_cases
        queries = sorted(c.question for c in evaluation_cases() if c.group == "policy")
    sections = load_sections()
    documents = [f"{s.heading}\n{s.text}" for s in sections]
    encode("warmup")
    builds, timings = [], []
    for _ in range(5):
        start = perf_counter_ns()
        vectors = np.stack([encode(d) for d in documents])
        builds.append(perf_counter_ns() - start)
        scores = {}
        for q in queries:
            start = perf_counter_ns()
            values = vectors @ encode(q)
            timings.append(perf_counter_ns() - start)
            scores[q] = [round(float(x), 6) for x in values]
    replay = dict(revision=REVISION, sections=[s.digest for s in sections],
                  similarities=[[round(float(x), 6) for x in row] for row in vectors @ vectors.T],
                  queries=scores)
    if args.evaluation:
        with args.output.open("x") as out:
            out.write(json.dumps(replay, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
        return
    index = Replay(sections, replay)
    questions = benchmark_cases()
    for mode in ("dense", "graph"):
        cutoff = calibrate(index, mode)
        elapsed = []
        for _ in range(5):
            for case in questions:
                start = perf_counter_ns()
                cosine = vectors @ encode(case.question)
                raw = [round(float(x), 6) for x in cosine]
                hits = index.rank(raw, case.day, mode, cutoff)
                answer(hits, case.day, sections)
                elapsed.append((perf_counter_ns() - start) / 1e6)
                if raw != scores[case.question]:
                    raise ValueError("Non-repeatable query encoding")
        print(f"{mode} local encoding to answer median {median(elapsed):.3f} ms "
              f"p95 {sorted(elapsed)[int(.95 * len(elapsed))-1]:.3f} ms")
    with args.output.open("x") as out:
        json.dump(replay, out, indent=2, ensure_ascii=False, allow_nan=False)
        out.write("\n")
    print(f"Median document encoding {median(builds)/1e6:.3f} ms, "
          f"query encoding + cosine {median(timings)/1e6:.3f} ms ({len(timings)} calls)")


if __name__ == "__main__":
    main()
