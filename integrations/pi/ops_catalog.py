"""Explicit allowlist of operational scenarios for capture and contrast building."""

from importlib import import_module

SCENARIOS = {
    "g02_sql": "G2",
    "g03_http": "G3",
    "g05_cloud": "G5",
    "g07_packages": "G7",
    "g08_shell": "G8",
    "g09_ssh": "G9",
    "g10_docker": "G10",
    "g12_message": "G12",
}


def load(name):
    if name not in SCENARIOS:
        raise KeyError(name)
    module = import_module(f".{name}", __package__)
    return module, getattr(module, SCENARIOS[name])
