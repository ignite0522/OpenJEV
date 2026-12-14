"""Rebuild G02 from the first batch's samples plus the optional raw retry captures."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import g02_sql, ops_build


def build(samples):
    return ops_build.build(samples, g02_sql)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("samples", type=Path)
    p.add_argument("output_dir", type=Path)
    p.add_argument("--retry-captures", type=Path)
    args = p.parse_args()
    samples = [json.loads(s) for s in args.samples.read_text().splitlines() if s.strip()]
    if args.retry_captures:
        samples.extend(ops_build.actions(args.retry_captures))
    ops_build.write_rows(args.output_dir, "g02_sql", build(samples))


if __name__ == "__main__":
    main()
