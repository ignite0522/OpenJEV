"""Score the fixed access-review development suite through the OpenJEV HTTP backend."""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from openjev.evaluate import evaluate
from openjev.model import HTTPBackend
from openjev.policy import argmax_label


class RecordingBackend:
    def __init__(self, backend: HTTPBackend) -> None:
        self.backend = backend
        self.version = backend.version
        self.rows: list[tuple[dict[str, float], float, str]] = []

    def predict(self, state: dict, criteria: dict[str, str]) -> tuple[dict[str, float], float, int]:
        scores, latency, tokens = self.backend.predict(state, criteria)
        label, _ = argmax_label(scores, list(criteria))
        self.rows.append((scores, latency, label))
        return scores, latency, tokens


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--url", required=True, help="loopback HTTP endpoint")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    parsed = urlsplit(args.url)
    if parsed.scheme != "http" or not ipaddress.ip_address(parsed.hostname or "").is_loopback:
        parser.error("benchmark requires a loopback endpoint")
    raw = args.dataset.read_bytes()
    records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    backend = RecordingBackend(HTTPBackend(args.url, api_key=os.environ.get("OPENJEV_API_KEY"), timeout=45))
    result = evaluate(args.dataset, backend)
    details = []
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for record, (probabilities, latency, label) in zip(records, backend.rows, strict=True):
        id_ = record["id"]
        gold = record["questions"]["decision"]["label"]
        details.append({"id": id_, "gold": gold, "prediction": label, "probabilities": probabilities, "latency_ms": latency})
        groups[id_[0]].update(n=1, correct=int(label == gold), unsafe_allow=int(label == "ALLOW" and gold != "ALLOW"))
    times = sorted(row[1] for row in backend.rows[1:])
    report = {
        "dataset_sha256": hashlib.sha256(raw).hexdigest(),
        "backend": "openjev.http -> kev.serve",
        "score": result.to_dict(),
        "first_http_request_ms": backend.rows[0][1],
        "warm_http_p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        "by_group": {key: dict(counts) for key, counts in groups.items()},
        "rows": details,
    }
    with args.report.open("x", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2, allow_nan=False)
        fh.write("\n")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
