"""uv run preview: builds the dev bootstrap's brokkr and midgard into target/, as a release does.

The dev bootstrap is staged into work/bootstrap (the repo is never written to) and built in the
stages of its Dockerfile: the brokkr release its next version starts from (stage 0, named by its
.github/scripts/stage0-version.sh and installed by gyllir) builds brokkr, which builds midgard.
--full then builds both again with that pair (stage 2). target/ is laid out as the .deb:
bin/brokkr (a driver running libexec/brokkr/brokkr on target/), include/ymir/<v> and
lib/libgymidgard-*_<v>.a; --wasm adds the midgard of wasm32-wasip1 in lib/wasm32-wasip1/.
"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

from . import start
from .common import (LOGS, TARGET, WASM_TRIPLE, WORK, die, load_config, rsync, run, save_config, say, short,
                     toml_version, wasm_env, write_if_changed)

MIDGARD = ("gymidgard_release", "gymidgard_debug", "gymidgard_tests")
MIDGARD_WASM = ("gymidgard_wasm_release", "gymidgard_wasm_debug")
# Built --release, as bootstrap's Dockerfile does: the YIL of every module compiled in one brokkr.
MIDGARD_RELEASE = ("gymidgard_release", "gymidgard_wasm_release")

# As the driver gyllir installs a brokkr release with: the std and the midgard of target/, unless
# the command line names an -iprefix of its own.
DRIVER = """#!/bin/sh
usr="$(cd "$(dirname "$0")/.." && pwd)"
for a in "$@"; do
    if [ "$a" = "-iprefix" ]; then exec "$usr/libexec/brokkr/brokkr" "-L$usr/lib" "$@"; fi
done
exec "$usr/libexec/brokkr/brokkr" -iprefix "$usr" "-L$usr/lib" "$@"
"""


def capture(cmd: list, cwd: Path) -> str:
    out = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True)
    if out.returncode != 0:
        die(f"`{' '.join(map(str, cmd))}` failed: {out.stderr.strip()}")
    return out.stdout.strip()


def stage0_version(bootstrap: Path) -> str:
    """The compiler the next release of bootstrap is built from, `<name> <version>` of a [compiler]
    table (a bare version, as an older stage0-version.sh prints, being a brokkr release)."""
    scripts = bootstrap / ".github" / "scripts"
    if not (scripts / "stage0-version.sh").exists():
        die(f"{bootstrap} has no .github/scripts/stage0-version.sh: check out a bootstrap holding brokkr and midgard")
    version = capture(["bash", scripts / "next-version.sh", "--patch-if-none"], cwd=bootstrap)
    stage0 = capture(["bash", scripts / "stage0-version.sh", version], cwd=bootstrap)
    return stage0 if " " in stage0 else f"brokkr {stage0}"


def stage0_compiler(stage0: str) -> str:
    """The [compiler] table of gyllir.toml naming the compiler `<name> <version>`, as bootstrap's Dockerfile writes it."""
    name, version = stage0.split()
    return f'[compiler]\nname = "{name}"\nversion = "{version}"\n'


def stage(bootstrap: Path) -> Path:
    """Copies the dev bootstrap into work/bootstrap, keeping the build caches of the last preview."""
    staged = WORK / "bootstrap"
    rsync(bootstrap, staged, "/.git", "/.deps", ".target", "/*.a", "/bin", "/ymirc.test", "/midgard_tests",
          "/ymirc/libymirc.a", "/ymirc/ymirc.test", "/brokkr/bin", "/midgard/*.a", "/midgard/midgard_tests",
          ".ymir_*", "/.idea", "gyllir.toml.override")
    return staged


def is_split(staged: Path) -> bool:
    """True for a bootstrap whose ymirc and midgard are packages of their own, building in their folder."""
    return (staged / "midgard" / "gyllir.toml").exists()


def midgard_targets(staged: Path, *names: str) -> tuple:
    return tuple(f"midgard.{n}" for n in names) if is_split(staged) else names


def midgard_dir(staged: Path) -> Path:
    return staged / "midgard" if is_split(staged) else staged


def brokkr_bin(staged: Path) -> Path:
    return (staged / "brokkr" / "bin" if is_split(staged) else staged / "bin") / "brokkr"


def build(staged: Path, compiler: str, targets: tuple, jobs: int, release: bool, env: dict | None = None) -> None:
    """Builds targets of the staged bootstrap with compiler, a [compiler] table of gyllir.toml, the release
    midgards always --release."""
    write_if_changed(staged / "gyllir.toml.override", compiler)
    for target in targets:
        say(f"building {target} (logs/{target}.log)")
        mode = release or target.split(".")[-1] in MIDGARD_RELEASE
        run([start.gyllir(), "build", target, "-j", str(jobs), *(["--release"] if mode else [])],
            cwd=staged, env=env, log=target)


def target_compiler() -> str:
    return f'[compiler]\nbin = "{TARGET / "bin" / "brokkr"}"\n'


def install_brokkr(staged: Path) -> None:
    binary = TARGET / "libexec" / "brokkr" / "brokkr"
    binary.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(brokkr_bin(staged), binary)
    driver = TARGET / "bin" / "brokkr"
    driver.parent.mkdir(parents=True, exist_ok=True)
    if driver.exists() and not driver.is_symlink() and driver.read_bytes()[:2] != b"#!":
        driver.unlink()
    write_if_changed(driver, DRIVER)
    driver.chmod(0o755)


def install_midgard(staged: Path, version: str) -> None:
    ms = short(version)
    (TARGET / "lib").mkdir(parents=True, exist_ok=True)
    for name in ("debug", "release", "tests"):
        lib = midgard_dir(staged) / f"libgymidgard_{name}.a"
        if not lib.exists():
            die(f"gyllir build produced no {lib.name}")
        shutil.copy2(lib, TARGET / "lib" / f"libgymidgard-{name}_{ms}.a")
    inc = TARGET / "include" / "ymir" / ms
    inc.mkdir(parents=True, exist_ok=True)
    run(["rsync", "-a", "--delete", "--include=*/", "--include=*.yr", "--exclude=*", "--prune-empty-dirs",
         f"{staged / 'midgard' / 'midgard'}/", f"{inc}/"])


def install_midgard_wasm(staged: Path, version: str) -> None:
    """The midgards of WebAssembly in lib/<triple>, where brokkr searches them for that target."""
    lib = TARGET / "lib" / WASM_TRIPLE
    lib.mkdir(parents=True, exist_ok=True)
    for name in ("debug", "release"):
        built = midgard_dir(staged) / f"libgymidgard_wasm_{name}.a"
        if not built.exists():
            die(f"gyllir build produced no {built.name}")
        shutil.copy2(built, lib / f"libgymidgard-{name}_{short(version)}.a")


def build_midgard(staged: Path, version: str, jobs: int, wasm: bool) -> None:
    build(staged, target_compiler(), midgard_targets(staged, *MIDGARD), jobs, release=False)
    install_midgard(staged, version)
    if wasm:
        build(staged, target_compiler(), midgard_targets(staged, *MIDGARD_WASM), jobs, release=False, env=wasm_env())
        install_midgard_wasm(staged, version)


def check(staged: Path, jobs: int) -> None:
    from .exec_ import compiler_command

    say("check: hello world through `exec`")
    tmp = WORK / "check"
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "main.yr").write_text('use std::io;\n\nfn main () {\n    println ("hello from the dev compiler");\n}\n')
    run(compiler_command([tmp / "main.yr", "-o", tmp / "main"]))
    run([tmp / "main"])

    say("check: midgard test suite")
    build(staged, target_compiler(), midgard_targets(staged, "midgard_tests"), jobs, release=False)
    run(["./midgard_tests"], cwd=midgard_dir(staged), log="midgard-tests")
    tail = (LOGS / "midgard-tests.log").read_bytes().replace(b"\0", b"").decode(errors="replace")
    print("\n".join(tail.splitlines()[-3:]))


def main() -> None:
    p = argparse.ArgumentParser(prog="preview", description=__doc__.splitlines()[0])
    p.add_argument("--full", action="store_true", help="then build brokkr and midgard again with the new pair (stage 2)")
    p.add_argument("--release", action="store_true", help="build brokkr in release (-O3), not debug")
    p.add_argument("--clean", action="store_true", help="start work/ and target/ over")
    p.add_argument("--no-midgard", action="store_true", help="rebuild brokkr only")
    p.add_argument("--wasm", action="store_true", help=f"also build the midgard of {WASM_TRIPLE}, with the wasi-sdk of toolchain/wasm")
    p.add_argument("--check", action="store_true", help="then compile and run a hello world and midgard's tests")
    p.add_argument("-j", "--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    args = p.parse_args()

    config = load_config()
    bootstrap = Path(config["repos"]["bootstrap"])
    if args.clean:
        say("cleaning work/, target/")
        for d in (WORK, TARGET):
            shutil.rmtree(d, ignore_errors=True)

    # A bootstrap branch may pin another gyllir than the one `start` installed.
    if config.get("toolchain") != start.pinned_toolchain(bootstrap):
        say("the checked-out bootstrap pins another gyllir")
        config["toolchain"] = start.install_toolchain(bootstrap, config, force=False)
        save_config(config)

    stage0 = stage0_version(bootstrap)
    staged = stage(bootstrap)
    version = toml_version(staged / "gyllir.toml")
    say(f"dev bootstrap {version}, stage 0 {stage0}")

    build(staged, stage0_compiler(stage0), ("brokkr",), args.jobs, args.release)
    install_brokkr(staged)
    if not args.no_midgard:
        build_midgard(staged, version, args.jobs, args.wasm)
    if args.full:
        if args.no_midgard and not (TARGET / "include" / "ymir" / short(version)).is_dir():
            die("--full builds brokkr against the midgard of target/: drop --no-midgard once")
        say("stage 2: building again with the new brokkr and midgard")
        build(staged, target_compiler(), ("brokkr",), args.jobs, args.release)
        install_brokkr(staged)
        if not args.no_midgard:
            build_midgard(staged, version, args.jobs, args.wasm)

    config["preview"] = {"version": version, "midgard": version, "stage0": stage0, "full": args.full}
    save_config(config)
    run([TARGET / "bin" / "brokkr", "--version"])
    if args.check:
        check(staged, args.jobs)
    say("done - `uv run exec <args>` compiles with it")
