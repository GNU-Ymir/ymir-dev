"""uv run bench: times bench/ with ymirc, an installed brokkr, g++, Rust and Python, and writes an HTML report.

Every program in bench/<lang>/ times itself: 2 warmup iterations, then 21 timed ones, printing one
elapsed time in ms per line, and may print `metric <name> <value>` lines measured outside them. Each
benchmark runs --rounds times per language, interleaved, with the ymirc/brokkr order flipped on each
round so drift in the machine does not favour one compiler. A benchmark without a Python or a
Rust version is not run in that language, nor in Rust when rustc is not on PATH.

--brokkr takes the brokkr to compare the preview against, the one on PATH by default.

Writes build/bench/results.json and build/bench/report.html. Build logs of failures are in
build/bench/logs/.
"""

import argparse
import datetime
import fnmatch
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .common import BUILD, ROOT, die, say
from .exec_ import compiler_command

SUITE = ROOT / "bench"
OUT = BUILD / "bench"
TEMPLATE = Path(__file__).with_name("bench_report.html")
CATEGORY = {
    "loop_sum": "core", "fib_recursive": "core",
    "array_fill_sum": "arrays", "array_sort": "arrays",
    "string_concat": "strings", "string_split": "strings",
    "map_insert": "map", "map_lookup": "map",
    "virtual_dispatch": "oop", "closures": "closures",
    "exceptions": "exceptions", "concurrency": "concurrency",
    "pool_spawn": "concurrency", "pool_compute": "concurrency", "pool_yield": "concurrency",
    "pool_pingpong": "concurrency", "pool_fanout": "concurrency", "pool_external": "concurrency",
    "pool_spawn_batch": "concurrency", "pool_fanout_batch": "concurrency",
}
BENCHES = list(CATEGORY)
MULTI_THREADED = {"concurrency"} | {b for b in CATEGORY if b.startswith("pool_")}
# The arguments a benchmark runs with, one row each, named <bench>/<suffix>.
VARIANTS = {"pool_compute": [("1w", ["1"]), ("2w", ["2"]), ("4w", ["4"])]}
WARMUP, REPS = 2, 21
# A benchmark is noisy when, for a compiled language, its slowest round median over its fastest
# exceeds this.
NOISY_RATIO = 1.25


def first_line(cmd: list, pattern: str) -> str:
    out = subprocess.run([str(c) for c in cmd], capture_output=True, text=True).stdout
    m = re.search(pattern, out, re.M)
    return m.group(1) if m else "unknown"


def brokkr_version(cmd: list) -> str:
    """The version a brokkr reports, released with the midgard of the same version."""
    out = subprocess.run([str(c) for c in cmd] + ["--version"], capture_output=True, text=True).stdout
    m = re.search(r"^brokkr (\S+)", out, re.M)
    if not m:
        die(f"`{' '.join(map(str, cmd))} --version` does not print a brokkr version")
    return m.group(1)


def resolve_brokkr(arg: str | None) -> Path:
    if arg is None:
        found = shutil.which("brokkr")
        if not found:
            die("no brokkr on PATH, pass --brokkr <path>")
        return Path(found)
    path = Path(arg).expanduser()
    if not path.exists():
        die(f"{path} does not exist")
    return path.resolve()


def fastest_cpu() -> int | None:
    """The CPU with the highest max frequency, cpu0 aside (it takes most interrupts)."""
    freqs = {}
    for d in Path("/sys/devices/system/cpu").glob("cpu[0-9]*"):
        f = d / "cpufreq" / "cpuinfo_max_freq"
        if f.exists():
            freqs[int(d.name[3:])] = int(f.read_text())
    candidates = {c: f for c, f in freqs.items() if c != 0} or freqs
    if not candidates:
        return None
    return max(candidates, key=lambda c: (candidates[c], c))


def performance_cpus() -> str | None:
    """The performance cores of a hybrid CPU, as a taskset list."""
    f = Path("/sys/devices/cpu_core/cpus")
    return f.read_text().strip() if f.exists() else None


def rows_of(bench: str) -> list:
    """(row name, extra arguments) of each run of a benchmark."""
    if bench not in VARIANTS:
        return [(bench, [])]
    return [(f"{bench}/{suffix}", extra) for suffix, extra in VARIANTS[bench]]


def cpufreq(cpu: int | None, name: str) -> str | None:
    f = Path(f"/sys/devices/system/cpu/cpu{cpu or 0}/cpufreq/{name}")
    return f.read_text().strip() if f.exists() else None


def power_profile() -> str | None:
    if shutil.which("powerprofilesctl") is None:
        return None
    out = subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else None


def power_warnings(host: dict) -> list:
    """What in the host's power settings makes timings slower or less stable."""
    warns = []
    # intel_pstate reports the powersave governor under every profile, its energy preference is what
    # tells them apart; other drivers have no preference and their governor is the setting.
    if host["epp"] is None and host["governor"] not in (None, "performance", "schedutil"):
        warns.append(f"governor {host['governor']}")
    if host["epp"] not in (None, "performance", "balance_performance"):
        warns.append(f"energy preference {host['epp']}")
    if host["profile"] not in (None, "performance", "balanced"):
        warns.append(f"power profile {host['profile']}")
    return warns


def cpu_model() -> str:
    m = re.search(r"^model name\s*:\s*(.+)$", Path("/proc/cpuinfo").read_text(), re.M)
    return m.group(1).strip() if m else "unknown CPU"


def build(key: str, cmd: list, log: Path) -> bool:
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as out:
        ok = subprocess.run([str(c) for c in cmd], stdout=out, stderr=subprocess.STDOUT).returncode == 0
    if not ok:
        print(f"  {key}: build failed, see {log}", file=sys.stderr)
    return ok


def rust_source(bench: str) -> Path | None:
    """The Rust version of a benchmark, if it has one and rustc is on PATH."""
    src = SUITE / "rust" / f"{bench}.rs"
    return src if src.exists() and shutil.which("rustc") else None


def build_all(benches: list, compilers: dict, opt: str, jobs: int) -> dict:
    """{(lang, bench): command to run it} for every build that succeeded; python needs none."""
    tasks = {}
    for b in benches:
        for key, compiler in compilers.items():
            exe = OUT / "bin" / key / b
            exe.parent.mkdir(parents=True, exist_ok=True)
            tasks[(key, b)] = ([*compiler, opt, SUITE / "ymir" / b / "__lib__.yr", "-o", exe], exe)
        exe = OUT / "bin" / "cpp" / b
        exe.parent.mkdir(parents=True, exist_ok=True)
        extra = ["-pthread"] if b in MULTI_THREADED else []
        tasks[("cpp", b)] = (["g++", opt, "-std=c++20", *extra, "-o", exe, SUITE / "cpp" / f"{b}.cpp"], exe)
        if src := rust_source(b):
            exe = OUT / "bin" / "rust" / b
            exe.parent.mkdir(parents=True, exist_ok=True)
            tasks[("rust", b)] = (["rustc", "-C", f"opt-level={opt[2:]}", "--edition", "2021", "-o", exe, src], exe)

    say(f"building {len(tasks)} programs")
    with ThreadPoolExecutor(jobs) as pool:
        done = {k: pool.submit(build, f"{k[0]}/{k[1]}", cmd, OUT / "logs" / k[0] / f"{k[1]}.log")
                for k, (cmd, _) in tasks.items()}
    cmds = {k: [str(tasks[k][1])] for k, f in done.items() if f.result()}
    for b in benches:
        if (SUITE / "python" / f"{b}.py").exists():
            cmds[("python", b)] = [sys.executable, str(SUITE / "python" / f"{b}.py")]
    return cmds


def run_once(cmd: list, cpus: int | str | None, timeout: float) -> tuple[list, dict] | str:
    """The samples and the metrics cmd prints, or why it produced no samples."""
    pin = ["taskset", "-c", str(cpus)] if cpus is not None else []
    try:
        out = subprocess.run(pin + cmd, cwd=SUITE / "python", capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"timed out after {timeout:.0f}s"
    if out.returncode != 0:
        return f"exit {out.returncode}: {out.stderr.strip()[-300:]}"
    samples, metrics = [], {}
    for line in out.stdout.splitlines():
        m = re.fullmatch(r"metric (\S+) (\S+)", line.strip())
        try:
            if m:
                metrics[m.group(1)] = float(m.group(2))
            else:
                samples.append(float(line))
        except ValueError:
            pass
    if len(samples) < REPS:
        return f"printed {len(samples)} samples, expected {REPS}"
    return samples, metrics


def stats(rounds: list, metrics: list) -> dict:
    """The distribution of the samples of every round, and the median of each metric over them."""
    s = sorted(x for r in rounds for x in r)
    n = len(s)
    names = {k for m in metrics for k in m}
    return {"median": statistics.median(s), "p25": s[n // 4], "p75": s[(3 * n) // 4],
            "min": s[0], "max": s[-1], "n": n, "rounds": [statistics.median(r) for r in rounds],
            "metrics": {k: statistics.median(m[k] for m in metrics if k in m) for k in sorted(names)}}


def is_noisy(results: dict) -> bool:
    for key in ("ymirc", "brokkr", "cpp", "rust"):
        r = results.get(key)
        if r and len(r["rounds"]) > 1 and max(r["rounds"]) / min(r["rounds"]) > NOISY_RATIO:
            return True
    return False


def main() -> None:
    p = argparse.ArgumentParser(prog="bench", description=__doc__.splitlines()[0])
    p.add_argument("benches", nargs="*", metavar="NAME",
                   help=f"benchmarks to run, shell-style patterns such as 'pool_*' (default: all of {', '.join(BENCHES)})")
    p.add_argument("--brokkr", metavar="PATH", help="brokkr to compare the preview against (default: the one on PATH)")
    p.add_argument("--rounds", type=int, default=3, help="runs of each benchmark per language (default: 3)")
    p.add_argument("-O", dest="opt", default="3", help="optimisation level of the Ymir, C++ and Rust builds (default: 3)")
    pin = p.add_mutually_exclusive_group()
    pin.add_argument("--cpu", type=int, help="CPU to pin single-threaded benchmarks to (default: the fastest one but cpu0)")
    pin.add_argument("--no-pin", action="store_true", help="do not pin benchmarks to a CPU")
    p.add_argument("--mt-cpus", metavar="LIST",
                   help="taskset CPU list to pin multi-threaded benchmarks to (default: the performance cores, if the CPU is hybrid)")
    p.add_argument("-j", type=int, default=os.cpu_count() or 4, help="parallel builds")
    args = p.parse_args()

    unknown = [b for b in args.benches if not fnmatch.filter(BENCHES, b)]
    if unknown:
        die(f"unknown benchmarks: {', '.join(unknown)}")
    benches = [b for b in BENCHES if any(fnmatch.fnmatch(b, pat) for pat in args.benches)] if args.benches else BENCHES
    if args.rounds < 1:
        die("--rounds must be at least 1")
    if shutil.which("g++") is None:
        die("g++ is missing")
    cpu = None if args.no_pin else args.cpu if args.cpu is not None else fastest_cpu()
    mt_cpus = None if args.no_pin else args.mt_cpus or performance_cpus()
    if (cpu is not None or mt_cpus is not None) and shutil.which("taskset") is None:
        die("taskset is missing, install util-linux or pass --no-pin")
    opt = f"-O{args.opt}"

    ymirc = compiler_command([])
    brokkr = resolve_brokkr(args.brokkr)
    ymir = brokkr_version(ymirc)
    other = brokkr_version([brokkr])
    series = {
        "ymirc": {"label": "ymirc", "version": f"brokkr {ymir} · Midgard {ymir}"},
        "brokkr": {"label": f"brokkr {other}", "version": f"brokkr {other} · Midgard {other}", "path": str(brokkr)},
        "cpp": {"label": "C++", "version": f"g++ {first_line(['g++', '-dumpfullversion'], r'^(\S+)')} {opt} -std=c++20"},
        "python": {"label": "Python", "version": first_line([sys.executable, "--version"], r"^Python (\S+)")},
    }
    if shutil.which("rustc"):
        rustc = first_line(["rustc", "--version"], r"^rustc (\S+)")
        series["rust"] = {"label": "Rust", "version": f"rustc {rustc} -C opt-level={args.opt}"}
    else:
        print("note: rustc is not on PATH, the Rust versions are not run", file=sys.stderr)
    say(f"ymirc: {series['ymirc']['version']}, brokkr: {series['brokkr']['version']} ({brokkr})")
    host = {"model": cpu_model(), "cpu": cpu, "mt_cpus": mt_cpus, "multi_threaded": sorted(MULTI_THREADED & set(benches)),
            "governor": cpufreq(cpu, "scaling_governor"),
            "epp": cpufreq(cpu, "energy_performance_preference"), "profile": power_profile()}
    host["warnings"] = power_warnings(host)
    if host["warnings"]:
        print(f"note: {', '.join(host['warnings'])}: timings are slower and less stable than on a performance setting",
              file=sys.stderr)

    shutil.rmtree(OUT / "bin", ignore_errors=True)
    shutil.rmtree(OUT / "logs", ignore_errors=True)
    cmds = build_all(benches, {"ymirc": ymirc, "brokkr": [str(brokkr)]}, opt, args.j)
    failures = [f"{series[k]['label']} / {b}: build failed" for k in ("ymirc", "brokkr", "cpp", "rust")
                for b in benches if (k, b) not in cmds and (k != "rust" or rust_source(b))]

    runs = [(name, b, extra) for b in benches for name, extra in rows_of(b)]
    samples = {(k, name): [] for (k, b) in cmds for name, _ in rows_of(b)}
    metrics = {key: [] for key in samples}
    broken = set()
    for r in range(args.rounds):
        compilers = ["ymirc", "brokkr"] if r % 2 == 0 else ["brokkr", "ymirc"]
        for name, b, extra in runs:
            for k in [*compilers, "cpp", "rust", "python"]:
                if (k, b) not in cmds or (k, name) in broken:
                    continue
                print(f"  round {r + 1}/{args.rounds}  {series[k]['label']:<10} {name}", flush=True)
                got = run_once(cmds[(k, b)] + extra, mt_cpus if b in MULTI_THREADED else cpu, timeout=600)
                if isinstance(got, str):
                    failures.append(f"{series[k]['label']} / {name}: {got}")
                    broken.add((k, name))
                else:
                    samples[(k, name)].append(got[0])
                    metrics[(k, name)].append(got[1])

    rows = []
    for name, b, _ in runs:
        results = {k: stats(samples[(k, name)], metrics[(k, name)])
                   if samples.get((k, name)) and (k, name) not in broken else None
                   for k in series}
        rows.append({"name": name, "category": CATEGORY[b], "noisy": is_noisy(results), "results": results})

    report = {
        "date": datetime.date.today().isoformat(), "opt": opt, "rounds": args.rounds, "warmup": WARMUP, "reps": REPS,
        "noisy_ratio": NOISY_RATIO, "series": series, "benches": rows, "failures": failures,
        "host": host,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "results.json").write_text(json.dumps(report, indent=1) + "\n")
    page = TEMPLATE.read_text()
    page = page.replace("__TITLE__", f"ymirc vs {series['brokkr']['label']}")
    # </ in a label would close the script element early.
    page = page.replace("/*__REPORT__*/null", json.dumps(report).replace("</", "<\\/"))
    (OUT / "report.html").write_text(page)

    print()
    print(f"{'bench':<18}{'ymirc':>10}{series['brokkr']['label']:>14}{'C++':>10}{'Rust':>10}{'Python':>10}{'brokkr/ymirc':>14}")
    for row in rows:
        m = {k: (v["median"] if v else None) for k, v in row["results"].items()}
        m.setdefault("rust", None)
        cell = lambda v, w: f"{v:>{w}.3f}" if v is not None else f"{'-':>{w}}"
        ratio = f"{m['brokkr'] / m['ymirc']:>13.2f}x" if m["brokkr"] and m["ymirc"] else f"{'-':>14}"
        print(f"{row['name']:<18}{cell(m['ymirc'], 10)}{cell(m['brokkr'], 14)}{cell(m['cpp'], 10)}{cell(m['rust'], 10)}{cell(m['python'], 10)}"
              f"{ratio}{'  noisy' if row['noisy'] else ''}")
    measured = [(row["name"], series[k]["label"], v["metrics"]) for row in rows
                for k, v in row["results"].items() if v and v["metrics"]]
    if measured:
        print()
        for name, label, ms in measured:
            print(f"{name:<18}{label:<12}" + "  ".join(f"{m} {v:g}" for m, v in ms.items()))
    for f in failures:
        print(f"failed: {f}", file=sys.stderr)
    if host["warnings"]:
        print(f"note: measured with {', '.join(host['warnings'])}", file=sys.stderr)
    say(f"report written to {OUT / 'report.html'}")
