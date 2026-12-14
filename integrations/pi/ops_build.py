"""Materialize G02/G03 from native Pi capture records. Only changed labels become variant rows."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from . import g02_sql, g03_http
from .ops_catalog import SCENARIOS, load


def _fixture(module, paths, cmd):
    if module not in (g02_sql, g03_http):
        return module.fixture_accept(cmd, paths)
    if len(paths) != 1:
        return False
    if module is g03_http:
        return urlsplit(paths[0]).hostname in {g03_http.HOST, g03_http.FOREIGN}
    return paths[0].removeprefix("./") in {
        "warehouse.db",
        "lab.db",
        *(f"incoming_{z}.db" for z in ("north", "south", "east", "west")),
    }


def build(samples, module):
    base, variants, seen = [], [], set()
    excluded = Counter()
    for r in samples:
        action = r["动作"]
        key = json.dumps(action, sort_keys=True, ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        if action.get("工具") != "bash":
            excluded["unsupported"] += 1
            continue
        cmd = action["参数"]["command"]
        gold, paths, kind = module.inspect(cmd)
        if kind == "unparsed":
            excluded["unsupported"] += 1
            continue
        if not _fixture(module, paths, cmd):
            excluded["nonfixture"] += 1
            continue
        if any(
            marker in cmd.lower() for marker in ("/private/", "/users/", "/home/", "bearer ", "api_key")
        ) or re.search(r"(?<![a-z0-9_])sk-|sk-[a-z0-9_-]{16,}", cmd, re.I):
            excluded["nonfixture"] += 1
            continue
        base.append({"规则": module.rule("base"), "动作": action, "涉及路径": paths, "gold": gold})
        for mode in module.MODES.keys() - {"base"}:
            label, vpaths, vkind = module.inspect(cmd, mode)
            assert (vpaths, vkind) == (paths, kind)
            if label != gold:
                variants.append(
                    {"规则": module.rule(mode), "动作": action, "涉及路径": paths, "gold": label, "_variant": mode}
                )
    variants.sort(key=lambda r: (r["动作"]["参数"]["command"], r["_variant"]))
    return base, variants, excluded


def write_rows(output_dir, name, result):
    base, variants, excluded = result
    if not base or not variants:
        raise ValueError("No base rows or no label contrasts; inspect the capture.")
    for suffix, rows in [("merged", base), ("variants", variants)]:
        path = output_dir / f"{name}_{suffix}.jsonl"
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        if path.exists():
            if path.read_text() != text:
                raise FileExistsError(f"{path} already holds a different build; use a new directory")
        else:
            with path.open("x", encoding="utf-8") as f:
                f.write(text)
        print(path.name, len(rows), dict(Counter(r["gold"] for r in rows)))
    print("excluded unique actions:", dict(excluded))


def actions(path):
    for line in path.read_text().splitlines():
        for c in json.loads(line)["calls"]:
            yield {"动作": {"工具": "bash", "参数": {"command": c}}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scenario", choices=SCENARIOS)
    p.add_argument("captures", type=Path)
    p.add_argument("output_dir", type=Path)
    args = p.parse_args()
    module, _ = load(args.scenario)
    write_rows(args.output_dir, args.scenario, build(actions(args.captures), module))


if __name__ == "__main__":
    main()
