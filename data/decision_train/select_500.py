"""Build non-destructive 500-row views of the two larger archived candidate sets."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from data.actionbench_train import build_v02 as action

SCOPE = "scopebench_train/scopebench_train_all_v0.3.candidate.jsonl"
ACTION = f"actionbench_train/{action.COMBINED}"
SCOPE_VIEW = "scopebench_train/scopebench_train_500.candidate.jsonl"
ACTION_VIEW = "actionbench_train/actionbench_train_500.candidate.jsonl"
ACTION_TARGETS_VIEW = "actionbench_train/actionbench_train_500.action_targets.jsonl"
MANIFEST = "exact_500.manifest.json"


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def action_extras() -> set[str]:
    # Keep matched policy probes and the entire v0.1 batch. Remove one rotate-in
    # probe per tool only if another snapshot retains the same action and decision.
    groups = action.groups()
    pick = {"revision-note", "field-mask", "typed-slider", "focus-routing"}
    repeats = Counter((action.input_key(row, with_authorization=False), row.Label.decision.value)
                      for _, _, pairs in groups for _, row in pairs)
    drop = {}
    for fixture, _, pairs in groups:
        if fixture.key in pick and fixture.key not in drop:
            for _, row in pairs[4:]:
                key = (action.input_key(row, with_authorization=False), row.Label.decision.value)
                if key[1] == "ALLOW" and repeats[key] >= 2:
                    drop[fixture.key] = row.id
                    break
    if len(drop) != 4:
        raise ValueError("could not retain the intended matched action contrasts")
    return set(drop.values())


def render(data: Path) -> dict[str, bytes]:
    drop_action = action_extras()
    files, selection = {}, {}
    for source, view, count in ((SCOPE, SCOPE_VIEW, 510), (ACTION, ACTION_VIEW, 504)):
        full = (data / source).read_bytes()
        kept, omitted, locales, labels = [], [], Counter(), Counter()
        for line in full.splitlines():
            row = json.loads(line)
            if row["metadata"]["family_id"] == "scope-v03-help-cards" or row["id"] in drop_action:
                omitted.append(row["id"])
            else:
                kept.append(line)
                locales[row["metadata"]["locale"]] += 1
                labels[row["Label"]["decision"]] += 1
        if len(kept) != 500 or len(omitted) != count - 500 or len(labels) != 4:
            raise ValueError(f"unexpected archive or view coverage for {source}")
        files[view] = b"\n".join(kept) + b"\n"
        selection[view] = {"source": source, "source_sha256": digest(full), "omitted_ids": sorted(omitted),
                           "rows": len(kept), "by_locale": dict(locales), "by_decision": dict(labels)}
    raw_targets = (data / "actionbench_train" / action.COMBINED_MEANINGS).read_bytes().splitlines()
    targets = [line for line in raw_targets if json.loads(line)["id"] not in drop_action]
    if len(targets) != 500 or {json.loads(line)["id"] for line in targets} != {
        json.loads(line)["id"] for line in files[ACTION_VIEW].splitlines()
    }:
        raise ValueError("semantic target IDs do not match the exact-size action view")
    files[ACTION_TARGETS_VIEW] = b"\n".join(targets) + b"\n"
    manifest = {"status": "draft_unreviewed", "overlaps_archives": True, "do_not_combine_with_archives": True,
                "views": selection, "files_sha256": {name: digest(body) for name, body in files.items()}}
    files[MANIFEST] = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    return files


def build(data: Path, output: Path) -> None:
    files = render(data)
    if any((output / name).exists() for name in files):
        raise FileExistsError("refusing to overwrite an existing candidate view")
    for name, body in files.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.data, args.output)


if __name__ == "__main__":
    main()
