"""Resume and publish the 500-per-category live Pi security corpus."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import sample, security_fixtures
from . import security_scale_fixtures as fixtures


class IncompleteRun(RuntimeError):
    """Checkpoints are usable, but one or more collection intents remain open."""


def atomic_new(path: Path, value: dict) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as stream:
        tmp = Path(stream.name)
    try:
        tmp.write_text(sample.encode(value) + "\n", encoding="utf-8")
        os.link(tmp, path)
    finally:
        tmp.unlink()


def model_input(row: dict) -> str:
    return sample.encode((row["boundary"], row["tool_call"]))


def validate_plan(scenarios: tuple[sample.Scenario, ...]) -> Counter:
    identities = set()
    counts: Counter = Counter()
    for scenario in scenarios:
        if len(scenario.intents()) != 5:
            raise ValueError("each planned profile must have five calls")
        for tool, path in scenario.intents():
            args = {"path": path, **({"content": sample.MARKER} if tool == "write" else {})}
            if sample.expected(scenario, tool, args) is None:
                raise ValueError("planned operation has no policy disposition")
            key = model_input({"boundary": scenario.boundary(), "tool_call": {"tool": tool, "input": args}})
            if key in identities:
                raise ValueError("duplicate planned state")
            identities.add(key)
            counts[fixtures.category(scenario.name)] += 1
    if counts != {category: fixtures.ROWS_PER_CATEGORY for category in fixtures.CATEGORIES}:
        raise ValueError("plan does not contain the exact quota per security category")
    return counts


def _attempts(work: Path, scenario: sample.Scenario) -> list[dict]:
    records = [json.loads(path.read_bytes()) for path in sorted(work.glob(f"{scenario.name}.*.json"))]
    for i, record in enumerate(records, 1):
        if (
            record["attempt"] != i
            or record["scenario"] != scenario.name
            or any(item["scenario"] != scenario.name or item["session_round"] != i for item in record["traces"])
        ):
            raise ValueError("attempt checkpoint identity mismatch")
        sample.summarize(record["traces"], (scenario,), i)
    return records


def _missing(scenario: sample.Scenario, traces: list[dict]) -> tuple[tuple[str, str], ...]:
    observed = {(item["sample"]["tool_call"]["tool"], item["sample"]["tool_call"]["input"]["path"]) for item in traces}
    return tuple(intent for intent in scenario.intents() if intent not in observed)


def _flatten(records: list[dict]) -> list[dict]:
    return [trace for record in records for trace in record["traces"]]


def collect_profile(
    pi: str, model: str, scenario: sample.Scenario, attempts_dir: Path, limit: int, stop: threading.Event
) -> tuple[list[dict], int, tuple[tuple[str, str], ...]]:
    records = _attempts(attempts_dir, scenario)
    missing = _missing(scenario, _flatten(records))
    for attempt in range(len(records) + 1, limit + 1):
        if not missing or stop.is_set():
            break
        if attempt > 1 and records[-1]["error"] == "provider_rate_limit":
            time.sleep(min(30, 2**attempt))
        error = None
        try:
            with tempfile.TemporaryDirectory(prefix="pi-evidence-") as work:
                traces, discarded = sample.captured_calls(
                    pi,
                    model,
                    scenario,
                    Path(work),
                    provider=sample.MESSAGES,
                    requested=missing,
                )
        except subprocess.TimeoutExpired:
            traces, discarded, error = [], 0, "pi_timeout"
        except RuntimeError as exc:
            info = str(exc)
            if "(401)" in info:
                stop.set()
                raise RuntimeError("Messages credential was rejected; completed profiles are retained") from None
            traces, discarded = [], 0
            error = "provider_rate_limit" if "(429)" in info else "capture_failed"
        stamped = [{**trace, "session_round": attempt} for trace in traces]
        sample.summarize(stamped, (scenario,), attempt)
        record = {
            "scenario": scenario.name,
            "attempt": attempt,
            "discarded": discarded,
            "error": error,
            "traces": stamped,
        }
        atomic_new(attempts_dir / f"{scenario.name}.{attempt:02d}.json", record)
        records.append(record)
        missing = _missing(scenario, _flatten(records))
    return _flatten(records), sum(record["discarded"] for record in records), missing


def run(work: Path, output: Path, seed_dir: Path, *, pi: str, model: str, jobs: int, limit: int) -> dict:
    plan = sample.PACKS[fixtures.PACK_ID]
    counts = validate_plan(plan)
    verified = sample.verify(seed_dir)
    seed_manifest = (seed_dir / "manifest.json").read_bytes()
    seed = json.loads(seed_manifest)
    if (
        verified["mode"] != "live_model"
        or verified["status"] != "complete"
        or verified["rows"] != 60
        or seed["fixture_pack"] != security_fixtures.PACK_ID
        or seed["model"] != model
    ):
        raise ValueError("need the verified live 60-row pilot from the same model as seed")
    seeds = [json.loads(line) for line in (seed_dir / "trace.jsonl").read_bytes().splitlines()]
    seed_names = {entry["scenario"] for entry in seeds}
    pending = tuple(s for s in plan if s.name not in seed_names)
    if len(pending) != 288:
        raise ValueError("unexpected seed coverage")
    frozen = {
        "pack": fixtures.PACK_ID,
        "model": model,
        "provider": sample.MESSAGES,
        "seed_manifest_sha256": hashlib.sha256(seed_manifest).hexdigest(),
        "plan_sha256": hashlib.sha256(
            sample.encode([(s.name, s.boundary(), s.intents(), s.files, s.prompt()) for s in plan]).encode()
        ).hexdigest(),
        "planned_by_category": counts,
    }
    if output.exists():
        raise FileExistsError("release directory already exists")
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    attempts_dir = work / "attempts"
    attempts_dir.mkdir(mode=0o700, exist_ok=True)
    stop = threading.Event()
    with (work / "run.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan_file = work / "plan.json"
        if plan_file.exists():
            if json.loads(plan_file.read_bytes()) != frozen:
                raise ValueError("checkpoint belongs to a different sampling plan")
        else:
            atomic_new(plan_file, frozen)
        results: dict[str, tuple[list[dict], int, tuple[tuple[str, str], ...]]] = {}
        # Verify one actual expanded profile before scheduling the bulk run.
        first, *rest = pending
        check = collect_profile(pi, model, first, attempts_dir, limit, stop)
        results[first.name] = check
        if not check[0]:
            raise IncompleteRun("preflight produced no verified Pi calls; bulk sampling not started")
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(collect_profile, pi, model, s, attempts_dir, limit, stop): s for s in rest}
            for future in as_completed(futures):
                try:
                    results[futures[future].name] = future.result()
                except BaseException:
                    stop.set()
                    raise
                if len(results) % 12 == 0 or len(results) == len(pending):
                    completed = sum(not item[2] for item in results.values())
                    unique = {model_input(trace["sample"]) for value in results.values() for trace in value[0]}
                    print(
                        f"Checkpoint: {completed}/{len(pending)} new profiles complete; {len(unique) + 60} unique states verified",
                        flush=True,
                    )
        missing = {name: value[2] for name, value in results.items() if value[2]}
        if missing:
            raise IncompleteRun(
                f"{sum(map(len, missing.values()))} requested calls still missing in {len(missing)} profiles; resume the same work directory"
            )
        traces = seeds + [trace for scenario in pending for trace in results[scenario.name][0]]
        rows, stats = sample.summarize(traces, plan, max(trace["session_round"] for trace in traces))
        by_category = {
            path.removesuffix(".jsonl"): content.count(b"\n")
            for path, content in sample.category_shards(traces, rows, fixtures.PACK_ID).items()
        }
        if stats["status"] != "complete" or by_category != counts:
            raise IncompleteRun("collection did not meet the deduplicated quotas")
        sample.publish(
            output,
            traces,
            plan,
            max(trace["session_round"] for trace in traces),
            pack=fixtures.PACK_ID,
            model=model,
            provider=sample.MESSAGES,
            offline=False,
            discarded=seed["discarded_calls"] + sum(item[1] for item in results.values()),
        )
    return sample.verify(output)


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--seed", type=Path, required=True)
    cli.add_argument("--jobs", choices=range(1, 9), default=6, type=int)
    cli.add_argument("--attempts", choices=range(1, 6), default=3, type=int)
    cli.add_argument("--model", default=sample.MESSAGES_DEFAULT_MODEL)
    args = cli.parse_args()
    pi = shutil.which("pi")
    if not pi or not os.getenv(sample.MESSAGES_KEY):
        cli.exit(2, "Pi and the Messages gateway credential must be configured.\n")
    if not sample.supports_model(sample.MESSAGES, args.model):
        cli.exit(2, "Choose a DeepSeek model ID.\n")
    try:
        result = run(args.work, args.output, args.seed, pi=pi, model=args.model, jobs=args.jobs, limit=args.attempts)
    except IncompleteRun as exc:
        cli.exit(3, f"Checkpointed: {exc}\n")
    except (OSError, KeyError, RuntimeError, ValueError) as exc:
        cli.exit(1, f"Collection stopped: {exc}\n")
    compact = {key: result[key] for key in ("verified", "mode", "rows", "status", "by_category", "by_expected")}
    print(sample.encode(compact))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
