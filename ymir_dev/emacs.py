"""uv run install-emacs [--dir DIR]: links yr-mode.el into DIR (~/.elisp by default), and ymir-lsp into Doom Emacs."""

import argparse
import filecmp
import os
import re
import shutil
from pathlib import Path

from .common import CONFIG, REPOS, ROOT, die, load_config, run, say

MODE = ROOT / "editors" / "emacs" / "yr-mode.el"


def install(directory: Path) -> None:
    """Links directory/yr-mode.el to the mode of the repo, so a `git pull` updates it in place."""
    if not MODE.exists():
        die(f"{MODE} is missing")
    link = directory / MODE.name
    if link.is_symlink() and link.resolve() == MODE.resolve():
        say(f"{link} already links to {MODE}")
        return
    directory.mkdir(parents=True, exist_ok=True)
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        # A copy installed by hand: kept aside when it differs, it may hold local changes.
        if not filecmp.cmp(link, MODE, shallow=False):
            backup = link.with_name(link.name + ".bak")
            shutil.move(link, backup)
            say(f"moved the previous {link} to {backup}")
        else:
            link.unlink()
    link.symlink_to(MODE)
    say(f"installed {link} -> {MODE}")

    # A compiled copy beside it would be loaded instead of the linked source.
    stale = link.with_suffix(".elc")
    if stale.exists():
        stale.unlink()
        say(f"removed the stale {stale}")


def doom_dir() -> Path | None:
    """The configuration directory of Doom Emacs, None without one."""
    home = Path.home()
    dirs = [Path(d) for d in [os.environ.get("DOOMDIR")] if d] + [home / ".config" / "doom", home / ".doom.d"]
    return next((d for d in dirs if (d / "init.el").exists()), None)


def lsp_package() -> Path:
    """The Emacs package of the ymir-lsp checkout."""
    repos = load_config().get("repos", {}) if CONFIG.exists() else {}
    return Path(repos.get("ymir-lsp", REPOS / "ymir-lsp")) / "emacs"


def enabled(init: str) -> str:
    """The init.el `init` with the module `ymir` enabled first under its :lang, unchanged if it already is."""
    code = re.sub(r";.*", "", init)
    lang = re.search(r"^[ \t]*:lang\b[^:]*", code, re.M)
    if lang and re.search(r"[\s(]ymir[\s)]", lang.group(0)):
        return init
    res, n = re.subn(r"^([ \t]*):lang\b[^\n]*\n", lambda m: f"{m.group(0)}{m.group(1)}ymir              ; ymir-lsp\n",
                     init, count=1, flags=re.M)
    if n == 0:
        die("no :lang section in the init.el of Doom, add `:lang ymir` to its doom! block")
    return res


def install_doom(directory: Path, package: Path, sync: bool) -> None:
    """Links `package` as the module :lang ymir of the Doom configuration `directory`, enables it, and syncs Doom."""
    link = directory / "modules" / "lang" / "ymir"
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        die(f"{link} exists and is not a link, move it away first")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(package)
    say(f"installed {link} -> {package}")

    init = directory / "init.el"
    before = init.read_text()
    after = enabled(before)
    if after != before:
        backup = init.with_name("init.el.bak")
        shutil.copy2(init, backup)
        init.write_text(after)
        say(f"enabled :lang ymir in {init}, the previous one is {backup}")

    doom = shutil.which("doom") or next(
        (str(d) for e in (".config/emacs", ".emacs.d") if (d := Path.home() / e / "bin" / "doom").exists()), None)
    if not sync or doom is None:
        say("run `doom sync`, then restart Emacs")
        return
    say("doom sync")
    run([doom, "sync"], log="doom-sync")
    say("restart Emacs to load it")


def main() -> None:
    p = argparse.ArgumentParser(prog="install-emacs", description=__doc__.splitlines()[0])
    p.add_argument("--dir", type=Path, default=Path.home() / ".elisp",
                   help="the directory to link the mode into (default: ~/.elisp)")
    p.add_argument("--no-doom", action="store_true", help="do not install the ymir-lsp module of Doom Emacs")
    p.add_argument("--no-sync", action="store_true", help="do not run `doom sync`")
    args = p.parse_args()

    directory = args.dir.expanduser()
    install(directory)
    print(f"Load it from your init file, if it is not yet:\n"
          f"  (add-to-list 'load-path \"{directory}\")\n"
          f"  (require 'yr-mode)\n"
          f"then M-x load-file RET {directory / MODE.name} RET to reload it in a running Emacs.")

    package = lsp_package()
    if args.no_doom:
        return
    if not (package / "ymir-lsp.el").exists():
        say(f"no Emacs package in {package}, ymir-lsp not installed")
    elif doom := doom_dir():
        install_doom(doom, package, not args.no_sync)
    else:
        print(f"For the language server, without Doom Emacs:\n"
              f"  (add-to-list 'load-path \"{package}\")\n"
              f"  (require 'ymir-lsp)\n"
              f"  (ymir-lsp-setup)")
