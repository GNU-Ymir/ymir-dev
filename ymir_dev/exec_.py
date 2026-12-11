"""uv run exec <args>: runs the target/ brokkr, on the std and the midgard it was built with."""

import os
import sys

from .common import ROOT, TARGET, die, load_config, short


def compiler_command(args: list) -> list:
    config = load_config()
    if "preview" not in config:
        die(f"no preview built yet, run `uv run preview` in {ROOT} first")
    brokkr = TARGET / "bin" / "brokkr"
    # ymirc falls back to /usr/include/ymir/<v> in silence when the one of target/ is missing.
    core = TARGET / "include" / "ymir" / short(config["preview"]["midgard"])
    if not brokkr.exists() or not core.is_dir():
        die(f"{brokkr} or {core} is missing, rerun `uv run preview` in {ROOT}")
    return [str(brokkr), *[str(a) for a in args]]


def main() -> None:
    cmd = compiler_command(sys.argv[1:])
    os.execv(cmd[0], cmd)
