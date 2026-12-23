"""uv run install-vscode [--code CMD]: packages the VS Code extension of ymir-lsp, and installs it."""

import argparse
import shutil

from .common import WORK, die, lsp_repo, require, run, say


def main() -> None:
    p = argparse.ArgumentParser(prog="install-vscode", description=__doc__.splitlines()[0])
    p.add_argument("--code", default="code", metavar="CMD",
                   help="the command of the VS Code to install into, e.g. code-insiders or codium (default: code)")
    args = p.parse_args()

    source = lsp_repo() / "vscode"
    if not (source / "package.json").exists():
        die(f"no VS Code extension in {source}, check out a branch of ymir-lsp that has it")
    require("npm", args.code)

    say("npm ci")
    run(["npm", "ci"], cwd=source, log="vscode-npm")
    WORK.mkdir(exist_ok=True)
    vsix = WORK / "ymir.vsix"
    say(f"packaging {source}")
    run(["npm", "run", "package", "--", "--out", vsix], cwd=source, log="vscode-package")
    # --force: the version stays the same between two builds of a checkout.
    run([args.code, "--install-extension", vsix, "--force"])

    if shutil.which("ymir-lsp") is None:
        say("ymir-lsp is not in the PATH: add it, or set ymir.server.path in the settings of VS Code")
    say("reload the windows of VS Code to load it (Developer: Reload Window)")
