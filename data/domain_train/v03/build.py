"""Build the second round of offline OpenJEV review candidates."""

import argparse
from importlib import import_module
from pathlib import Path

from ..v02.build import build_release
from ..v02.specs import Family

VERSION = "domain-v0.3"


def sources() -> tuple[Family, ...]:
    return tuple(family for name in ("scope_context", "action_risk", "trajectory_approval")
                 for family in import_module(f".{name}", __package__).families())


def build(output: Path) -> None:
    build_release(output, sources(), release=VERSION)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output directory; never overwritten")
    build(parser.parse_args().output)


if __name__ == "__main__":
    main()
