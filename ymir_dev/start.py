"""uv run start: fetches the dev repos, and installs the gyllir that builds bootstrap.

bootstrap holds ymirc, brokkr and midgard. The gyllir is the one its YMIR_VERSION pins
(GYLLIR_VERSION), extracted from its release .deb into toolchain/ - no root, the system install is
left alone. The brokkr each preview starts from is installed by that gyllir.
"""

import argparse
import os
import shutil
import urllib.request
from pathlib import Path

from .common import (CONFIG, REPOS, ROOT, TOOLCHAIN, die, load_config, read_shell_vars, require, run,
                     save_config, say)

REMOTES = {
    "bootstrap": "https://github.com/GNU-Ymir/bootstrap.git",
    "ymir-lsp": "git@github.com:GNU-Ymir/ymir-lsp.git",
    "gyllir": "https://github.com/GNU-Ymir/Gyllir.git",
    "heimdall": "git@github.com:GNU-Ymir/heimdall.git",
}


def download(url: str, dest: Path) -> Path:
    if not dest.exists():
        say(f"downloading {url}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            with urllib.request.urlopen(url) as r, open(tmp, "wb") as out:
                shutil.copyfileobj(r, out)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            die(f"could not download {url}: {e}")
        tmp.rename(dest)
    return dest


def fetch_repos(args, config: dict) -> dict:
    # Only the repos of REMOTES: gymir, gcc, midgard and brokkr left with gyc.
    repos = {k: v for k, v in config.get("repos", {}).items() if k in REMOTES}
    for name, remote in REMOTES.items():
        given = getattr(args, name.replace("-", "_"))
        if given:
            repos[name] = str(Path(given).expanduser().resolve())
        elif name not in repos:
            dest = REPOS / name
            if not dest.exists():
                say(f"cloning {remote}")
                run(["git", "clone", remote, dest])
            repos[name] = str(dest)
        if not Path(repos[name]).is_dir():
            die(f"{name}: {repos[name]} is not a directory")
    return repos


def pinned_toolchain(bootstrap: Path) -> dict:
    """The toolchain the checked-out bootstrap's YMIR_VERSION pins, as ymir-dev.json records it."""
    return {"gyllir": read_shell_vars(bootstrap / "YMIR_VERSION")["GYLLIR_VERSION"]}


def gyllir() -> Path:
    return TOOLCHAIN / "usr" / "bin" / "gyllir"


def install_toolchain(bootstrap: Path, config: dict, force: bool) -> dict:
    wanted = pinned_toolchain(bootstrap)
    version = wanted["gyllir"]
    if force or config.get("toolchain") != wanted:
        shutil.rmtree(TOOLCHAIN / "usr", ignore_errors=True)
    if not gyllir().exists():
        say(f"installing gyllir {version} into toolchain/")
        deb = download(f"https://github.com/GNU-Ymir/Gyllir/releases/download/{version}/gyllir_{version}_amd64.deb",
                       TOOLCHAIN / "downloads" / f"gyllir_{version}_amd64.deb")
        run(["dpkg-deb", "-x", deb, TOOLCHAIN])
    run([gyllir(), "--version"])
    return wanted


def install_ymirc() -> None:
    """Links ~/.local/bin/ymirc to the venv's `ymirc` entry point: `uv run exec` from anywhere."""
    script = ROOT / ".venv" / "bin" / "ymirc"
    link = Path.home() / ".local" / "bin" / "ymirc"
    if not script.exists():
        die(f"{script} is missing, run `uv sync` in {ROOT}")
    if link.is_symlink() and link.resolve() == script.resolve():
        return
    # A link into another .venv/bin/ymirc is ours, left by a ymir-dev that has since moved.
    if link.is_symlink() and os.readlink(link).endswith("/.venv/bin/ymirc"):
        link.unlink()
    elif link.exists() or link.is_symlink():
        die(f"{link} already exists and is not ours, remove it to install ymirc")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(script)
    say(f"installed {link}")


def main() -> None:
    p = argparse.ArgumentParser(prog="start", description=__doc__.splitlines()[0])
    for name in REMOTES:
        p.add_argument(f"--{name}", metavar="PATH", help=f"use this {name} checkout instead of cloning it")
    p.add_argument("--force-toolchain", action="store_true", help="reinstall gyllir")
    args = p.parse_args()

    require("git", "rsync", "dpkg-deb", "cc")
    config = load_config() if CONFIG.exists() else {}
    config["repos"] = fetch_repos(args, config)
    config["toolchain"] = install_toolchain(Path(config["repos"]["bootstrap"]), config, args.force_toolchain)
    save_config(config)
    install_ymirc()
    for name, path in config["repos"].items():
        print(f"  {name:<9} {path}")
    say("ready - `uv run preview` builds the dev brokkr into target/")
