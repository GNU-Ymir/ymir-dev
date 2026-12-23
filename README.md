# ymir-dev

Builds a preview brokkr and midgard from the dev bootstrap, and compiles with them.

```sh
uv run start      # clone bootstrap (ymirc, brokkr and midgard), ymir-lsp, gyllir and heimdall into repos/,
                  # install the gyllir that bootstrap's YMIR_VERSION pins into toolchain/
uv run preview    # build brokkr and midgard from the dev bootstrap into target/
uv run exec main.yr -o main   # target/bin/brokkr <args>, on the std and the midgard of target/
ymirc main.yr -o main         # the same, from any directory
uv run tests                  # compile and run tests/, checking their expected outputs
uv run bench                  # time bench/ with ymirc, brokkr, C++, Rust and Python, into an HTML report
uv run install-emacs          # link editors/emacs/yr-mode.el into ~/.elisp (--dir to choose)
                              # and the emacs/ of ymir-lsp into Doom Emacs, as its module :lang ymir (--no-doom)
uv run install-vscode         # package the vscode/ of ymir-lsp and install it (--code codium for another VS Code)
```

`preview` builds whatever bootstrap has checked out, branch and uncommitted changes included, in
the stages of bootstrap's `Dockerfile`. The brokkr release the next version of bootstrap starts
from (bootstrap's `.github/scripts/stage0-version.sh`, installed by gyllir) builds `brokkr`, and
that brokkr builds midgard. `--full` then builds both again with that pair, as the released
`.deb` is. When the checked-out bootstrap pins another gyllir than `toolchain/` holds, `preview`
reinstalls it first, so switching bootstrap branches needs no new `start`.

`target/` is laid out as the `.deb`: `bin/brokkr` is a driver running `libexec/brokkr/brokkr` with
`-iprefix target -L target/lib` (unless the command line gives an `-iprefix`), as gyllir does for
the brokkr releases it installs. The `tests` and `bench` commands use it.

`start` also installs `~/.local/bin/ymirc`, a symlink to the project venv's `ymirc` entry point. The
project is installed editable, and `ymirc` follows whatever the last `uv run preview` built.

## Tests

```sh
uv run tests                      # every case, in debug (-g) and release (-O2)
uv run tests generators -m debug  # the cases whose path contains `generators`, in debug only
uv run tests --update             # write what the failing runs produced as their expected files
```

Compiles each `tests/<suite>/<name>.yr` with the preview brokkr, runs it (once more per line of its
`.env`), and checks what it did against the files of the same basename:

| file | checks |
|---|---|
| `<name>.out` | the exact stdout (required) |
| `<name>.status` | the exit status, a number or a signal name like `SIGABRT` (default `0`) |
| `<name>.stderr` | lines the stderr must contain, in that order (the panic trace differs with `-g`) |
| `<name>.in` | fed to stdin |
| `<name>.flags` | extra compiler flags |
| `<name>.env` | more environments to run it in, one per line of `VAR=value` assignments |
| `<name>.lib` | packages to build first and compile it with, one per line: a directory of the suite holding a `__lib__.yr`, `ylib` (a library of YIL) or `a` (an archive), and flags |
| `<name>.cerr` | lines the compilation must print, in that order: the case must fail to compile, and is not run |

A case is a file of its suite itself: the `.yr` files of its subdirectories are the packages a `.lib` builds.

A failing run leaves its binary, stdout, stderr and status in `build/tests/<suite>/<name>.<mode>.*`
(`<name>.<mode>.<n>.*` for the `n`-th line of the `.env`).
To add a case, write the `.yr`, run `uv run tests <name> --update`, and **read the `.out` it wrote**
before committing it. `--update` writes `.out` and `.status` only. A `.stderr` or a `.cerr` is written by hand.

## Benchmarks

```sh
uv run bench                          # every benchmark, the preview against the brokkr on PATH
uv run bench --brokkr /path/to/brokkr # against any other brokkr
uv run bench map_insert map_lookup    # only these benchmarks
uv run bench 'pool_*'                 # the benchmarks matching a shell-style pattern
```

`bench/` holds each benchmark once per language: `ymir/<name>/__lib__.yr`, `cpp/<name>.cpp`,
`rust/<name>.rs` and `python/<name>.py` (the last two optional, a benchmark without one is not run in
that language, and the Rust ones only with a `rustc` on `PATH`). Every program times
itself (2 warmup iterations, then 21 timed ones, one ms value per line), and may print
`metric <name> <value>` lines measured outside the timed iterations, which the report shows under
the timings (the median over the rounds). A benchmark listed in `VARIANTS` (`ymir_dev/bench.py`)
runs once per set of arguments, as one row each (`pool_compute/1w`, `/2w`, `/4w`: its workers). The
C++ counterparts of the `pool_*` benchmarks run C++20 coroutines on the executor of `cpp/_pool.hpp`, of the
design of the Ymir `TaskPool` (a queue per worker and one for the tasks scheduled from outside, stealing, a
semaphore per worker woken only while no worker searches, a lock-free task state per coroutine), so the
gap measures the Ymir code generation and runtime, not the algorithm. The preview brokkr (`ymirc`), the other brokkr and `g++` build them at `-O3`, and
`rustc` at `-C opt-level=3` (`-O` to change both). The Rust versions use the standard library only: a
`HashMap` hashed by SipHash, a panic caught by `catch_unwind` for an exception, `thread::scope` for
`concurrency`, and none of the `pool_*` benchmarks. Each benchmark then runs `--rounds` times per language (3 by default). The rounds are
interleaved and flip the ymirc/brokkr order each time, so a drift in the machine hits both compilers
alike.

Single-threaded benchmarks are pinned to the fastest CPU but cpu0 (`--cpu N` picks one), and the
multi-threaded ones (`concurrency` and the `pool_*` ones) to the performance cores of a
hybrid CPU (`/sys/devices/cpu_core/cpus`; `--mt-cpus LIST` picks a taskset list, and they run
unpinned on a CPU that is not hybrid). `--no-pin` turns both off. A benchmark whose round medians differ by more than 25% for a compiled language is
marked noisy and left out of the summary. On a power-saving profile, tight loops can run 3× slower
from one run to the next. The report flags that setting, and `powerprofilesctl set performance`
before a run gives numbers worth comparing.

The results land in `build/bench/results.json` and `build/bench/report.html`. The report has
the speedup of ymirc over the other brokkr, each language against C++, and every median with its
p25–p75 range. The logs of failed builds are in `build/bench/logs/`.

## Releasing

Releases are made in bootstrap: dispatch its *Release* workflow on a commit whose CI passed. The
version comes from the pull requests merged since the last tag, and the `.deb` ships brokkr and
midgard together. See bootstrap's `README.md`.

## Existing checkouts

To reuse existing checkouts instead of cloning, pass them to `start` once (they are remembered in
`ymir-dev.json`):

```sh
uv run start --bootstrap ~/ymir/bootstrap --gyllir ~/ymir/gyllir
```

`preview` options: `--full` (stage 2), `--release` (brokkr at `-O3`), `--check` (then compile and
run a hello world and midgard's test suite), `--no-midgard` (brokkr only), `--clean`, `-j N`. Later
runs are incremental, except that midgard is built again whenever brokkr changes.

## What goes where

| dir | contents |
|---|---|
| `repos/` | the clones made by `start` |
| `toolchain/` | the pinned gyllir, extracted from its release .deb (no root needed) |
| `work/bootstrap` | the staged copy of the dev bootstrap, with its build caches |
| `tests/` | the execution tests of `uv run tests` |
| `build/tests` | the runs of the failing tests |
| `bench/` | the benchmarks of `uv run bench`, in Ymir, C++, Rust and Python |
| `build/bench` | their binaries, `results.json` and `report.html` |
| `target/` | the preview install: `bin/brokkr`, `libexec/brokkr/brokkr`, `include/ymir/<v>`, `lib/libgymidgard-*_<v>.a` |
| `logs/` | the build log of each target, and of the midgard tests of `--check` |

`preview` never writes into the repos: it stages bootstrap into `work/bootstrap`, and builds
there with a `gyllir.toml.override` naming the compiler of each stage.
