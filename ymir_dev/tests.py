"""uv run tests: compiles and runs tests/**/*.yr with the target/ compiler, against their expected outputs.

A case is tests/<suite>/<name>.yr, next to files of the same basename:

    <name>.out     the exact stdout of the program (required)
    <name>.status  its exit status, a number or a signal name as SIGABRT (default 0)
    <name>.stderr  lines its stderr must contain, in that order (the text differs with -g)
    <name>.in      its stdin (default empty)
    <name>.flags   extra compiler flags, on one line
    <name>.env     more environments to run it in, one per line of VAR=value assignments
    <name>.lib     packages to build first and compile the case with, one per line: a directory of the
                   suite holding a __lib__.yr, `ylib` or `a` for a library of YIL or an archive, and flags,
                   a --target among them replacing the one of --wasm
    <name>.cerr    lines the compilation must print, in that order: the case must fail to compile, and
                   is not run

Each case is compiled once per mode, `debug` (-g) and `release` (-O2) by default, and run in the
inherited environment, then once more per line of its .env. The output of a failing run is left in
build/tests/<suite>/<name>.<mode>[.<n>].{out,err,status}, <n> numbering the lines of the .env;
--update writes it as the expected files instead.

--wasm compiles the cases for wasm32-wasip1 instead (`uv run preview --wasm` builds its midgard) and runs
them under the wasmtime of toolchain/wasm, its directory mapped and its .env passed: a trap is a SIGABRT.
The suites of WASM_UNSUPPORTED are left out, and so is a case with a <name>.nowasm, which says why.

A case is a file of its suite itself: the .yr files of its subdirectories are the packages a .lib builds.
"""

import argparse
import difflib
import os
import re
import shlex
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .common import BUILD, ROOT, WASM_TRIPLE, die, say, wasi_sdk, wasmtime
from .exec_ import compiler_command

TESTS = ROOT / "tests"
OUT = BUILD / "tests"
MODES = {"debug": ["-g"], "release": ["-O2"]}
ANSI = re.compile(r"\x1b\[[0-9;]*m")

# The suites a WebAssembly program cannot run: sockets, and the collector's threads, forks and signals
WASM_UNSUPPORTED = ("net", "nidhogg")

# The exit status of wasmtime on a trap, what an abort is in WebAssembly
WASM_TRAP = 134

# The bytes of native stack wasmtime lets the module use, as many as its linear stack can hold frames for
WASM_STACK = 8 * 1024 * 1024


@dataclass
class Result:
    case: Path
    mode: str
    env: str
    ok: bool
    report: str = ""
    produced: dict | None = None
    stderr_ok: bool = True


def status_name(code: int) -> str:
    if code < 0:
        try:
            return signal.Signals(-code).name
        except ValueError:
            return f"signal {-code}"
    return str(code)


def expected(case: Path, ext: str, default: str | None = None) -> str | None:
    path = case.with_suffix(ext)
    return path.read_text() if path.exists() else default


def stderr_missing(want: str, got: str) -> list:
    """The lines of want that got does not contain, in order."""
    lines, missing, at = got.splitlines(), [], 0
    for line in want.splitlines():
        found = next((i for i in range(at, len(lines)) if line in lines[i]), None)
        if found is None:
            missing.append(line)
        else:
            at = found + 1
    return missing


def diff(want: str, got: str, what: str) -> str:
    return "".join(difflib.unified_diff(want.splitlines(True), got.splitlines(True),
                                        f"expected {what}", f"actual {what}"))


def environments(case: Path) -> list:
    """The environments to run the case in: the inherited one, then one per line of its .env."""
    lines = [line.strip() for line in expected(case, ".env", "").splitlines()]
    return ["", *(line for line in lines if line)]


def build_libraries(case: Path, mode: str, target: list, work: Path) -> tuple:
    """Builds the packages of the case's .lib for the mode into work.

    Returns the arguments compiling the case with them, and the output of the build that failed, None if none did."""
    args = []
    for line in expected(case, ".lib", "").splitlines():
        words = shlex.split(line)
        if not words:
            continue
        package, kind, *flags = words
        source = case.parent / package
        out = work / f"lib{source.name}.{case.stem}.{mode}.{kind}"
        common = [*([] if "--target" in flags else target), *MODES[mode], *flags, "__lib__.yr"]
        steps = [compiler_command([*common, "-fylib", out])] if kind == "ylib" else \
            [compiler_command([*common, "-c", "-o", out.with_suffix(".o")]), ["ar", "rcs", out, out.with_suffix(".o")]]
        for step in steps:
            built = subprocess.run(step, cwd=source, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if built.returncode != 0:
                return args, f"building {package} failed:\n" + ANSI.sub("", built.stdout)
        args += [out, "-I", source.relative_to(TESTS)]
    return args, None


def run_case(case: Path, mode: str, timeout: float, wasm: bool) -> list:
    rel = case.relative_to(TESTS)
    work = OUT / rel.parent
    work.mkdir(parents=True, exist_ok=True)
    binary = work / f"{case.stem}.{mode}{'.wasm' if wasm else ''}"
    flags = shlex.split(expected(case, ".flags", ""))
    target = ["--target", WASM_TRIPLE] if wasm else []
    envs = environments(case)
    libraries, failure = build_libraries(case, mode, target, work)
    if failure is not None:
        return [Result(case, mode, env, False, failure) for env in envs]

    # Compiled from tests/, so that the paths in the diagnostics and panics are rel. Both streams
    # are read: the diagnostics go to one or the other depending on the compiler.
    compiled = subprocess.run(compiler_command([*target, *MODES[mode], *flags, rel, *libraries, "-o", binary]), cwd=TESTS,
                              env={**os.environ, "WASI_SDK_PATH": str(wasi_sdk())} if wasm else None,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    want_cerr = expected(case, ".cerr")
    if want_cerr is not None:
        return [compile_error(case, mode, env, compiled, want_cerr) for env in envs]
    if compiled.returncode != 0:
        report = "compilation failed:\n" + ANSI.sub("", compiled.stdout)
        return [Result(case, mode, env, False, report) for env in envs]

    results = [run_binary(case, mode, env, f".{i}" if i else "", binary, timeout, wasm)
               for i, env in enumerate(envs)]
    if all(r.ok for r in results):
        binary.unlink(missing_ok=True)
    return results


def compile_error(case: Path, mode: str, env: str, compiled: subprocess.CompletedProcess, want: str) -> Result:
    """The result of a case whose compilation must fail, printing the lines of its .cerr."""
    if compiled.returncode == 0:
        return Result(case, mode, env, False, "compiled, but its .cerr expects the compilation to fail")
    got = ANSI.sub("", compiled.stdout)
    if missing := stderr_missing(want, got):
        return Result(case, mode, env, False, "the compilation lacks:\n" + "".join(f"  {m}\n" for m in missing)
                      + "it printed:\n" + got)
    return Result(case, mode, env, True)


def wasm_command(binary: Path, variables: dict) -> list:
    """The wasmtime command running binary, with the exceptions of WebAssembly, its directory as the current one and
    the variables of its environment."""
    passed = [a for name, value in variables.items() for a in ("--env", f"{name}={value}")]
    return [wasmtime(), "run", "-W", "exceptions=y", "-W", f"max-wasm-stack={WASM_STACK}", "--dir", ".::.",
            *passed, binary.name]


def run_binary(case: Path, mode: str, env: str, suffix: str, binary: Path, timeout: float, wasm: bool) -> Result:
    rel = case.relative_to(TESTS)
    work = binary.parent
    variables = dict(assignment.split("=", 1) for assignment in shlex.split(env))
    command = wasm_command(binary, variables) if wasm else [binary]
    try:
        ran = subprocess.run(command, cwd=work, input=expected(case, ".in", ""),
                             env={**os.environ, **variables},
                             capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return Result(case, mode, env, False, f"timed out after {timeout}s")
    code = -signal.SIGABRT if wasm and ran.returncode == WASM_TRAP else ran.returncode
    got_status, got_err = status_name(code), ANSI.sub("", ran.stderr)
    want_out = expected(case, ".out")
    want_status = expected(case, ".status", "0").strip()
    want_err = expected(case, ".stderr", "")

    report = []
    if want_out is None:
        report.append(f"no {rel.with_suffix('.out')}")
    elif ran.stdout != want_out:
        report.append(diff(want_out, ran.stdout, "stdout"))
    if got_status != want_status:
        report.append(f"exit status {got_status}, expected {want_status}")
    if missing := stderr_missing(want_err, got_err):
        report.append("stderr lacks:\n" + "".join(f"  {m}\n" for m in missing))
    if report and got_err:
        report.append("stderr:\n" + got_err)
    produced = {".out": ran.stdout, ".err": got_err, ".status": got_status + "\n"}
    if not report:
        for ext in produced:
            (work / f"{case.stem}.{mode}{suffix}{ext}").unlink(missing_ok=True)
        return Result(case, mode, env, True)
    for ext, text in produced.items():
        (work / f"{case.stem}.{mode}{suffix}{ext}").write_text(text)
    return Result(case, mode, env, False, "\n".join(report), produced, not missing)


def run_name(r: Result) -> str:
    return f"{r.case.relative_to(TESTS).with_suffix('')} [{' '.join(filter(None, (r.mode, r.env)))}]"


def update(result: Result) -> None:
    """Writes what the run produced as the expected files of its case."""
    case, produced = result.case, result.produced
    case.with_suffix(".out").write_text(produced[".out"])
    status = case.with_suffix(".status")
    if produced[".status"].strip() == "0":
        status.unlink(missing_ok=True)
    else:
        status.write_text(produced[".status"])


def collect(filters: list, wasm: bool) -> list:
    cases = sorted(c for c in TESTS.rglob("*.yr") if len(c.relative_to(TESTS).parts) == 2)
    if wasm:
        cases = [c for c in cases if c.relative_to(TESTS).parts[0] not in WASM_UNSUPPORTED
                 and not c.with_suffix(".nowasm").exists()]
    if filters:
        cases = [c for c in cases if any(f in str(c.relative_to(TESTS)) for f in filters)]
    return cases


def main() -> None:
    p = argparse.ArgumentParser(prog="tests", description=__doc__.splitlines()[0])
    p.add_argument("filters", nargs="*", help="run the cases whose path under tests/ contains one of them")
    p.add_argument("-m", "--mode", action="append", choices=MODES,
                   help="a mode to run the cases in (repeatable, default: all)")
    p.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    p.add_argument("-t", "--timeout", type=float, default=10.0, help="seconds a program may run")
    p.add_argument("-l", "--list", action="store_true", help="list the cases and exit")
    p.add_argument("--update", action="store_true",
                   help="write the output of the failing runs as their expected .out/.status")
    p.add_argument("--wasm", action="store_true", help=f"compile for {WASM_TRIPLE} and run under wasmtime")
    args = p.parse_args()

    cases = collect(args.filters, args.wasm)
    if not cases:
        die(f"no case under {TESTS} matches {' '.join(args.filters)}")
    if args.list:
        print("\n".join(str(c.relative_to(TESTS)) for c in cases))
        return
    modes = args.mode or list(MODES)
    say(f"{len(cases)} cases x {', '.join(modes)}{f' on {WASM_TRIPLE}' if args.wasm else ''}")

    with ThreadPoolExecutor(args.jobs) as pool:
        futures = [pool.submit(run_case, c, m, args.timeout, args.wasm) for c in cases for m in modes]
        results = []
        for future in futures:
            for r in future.result():
                results.append(r)
                name = run_name(r)
                print(f"\033[1;32mok\033[0m   {name}" if r.ok else f"\033[1;31mFAIL\033[0m {name}", flush=True)

    failed = [r for r in results if not r.ok]
    for r in failed:
        print(f"\n\033[1;31m--- {run_name(r)}\033[0m\n{r.report.rstrip()}", flush=True)
    if args.update:
        # One mode's output per case: the expected files are the same for every mode.
        done = set()
        for r in failed:
            if r.produced is not None and r.case not in done:
                update(r)
                done.add(r.case)
                say(f"updated {r.case.relative_to(TESTS).with_suffix('')} from its {' '.join(filter(None, (r.mode, r.env)))} run")
        # --update never writes a .stderr: a run lacking one of its lines still fails.
        failed = [r for r in failed if r.produced is None or not r.stderr_ok]
    print()
    if failed:
        die(f"{len(failed)} of {len(results)} runs failed")
    say(f"all {len(results)} runs passed")
