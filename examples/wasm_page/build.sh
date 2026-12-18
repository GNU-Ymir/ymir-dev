#!/bin/sh
# Compiles main.yr with the preview brokkr of ymir-dev, and makes index.html of page.html, wasi.js, main.wasm and
# main.yr, a page with nothing to load that opens from file://
set -e
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
export WASI_SDK_PATH="${WASI_SDK_PATH:-$(ls -d "$root"/toolchain/wasm/wasi-sdk-*/ | tail -1)}"
"$root/target/bin/brokkr" --target wasm32-wasip1 -O2 "$here/main.yr" -o "$here/main.wasm"
"$WASI_SDK_PATH/bin/llvm-strip" "$here/main.wasm"
python3 - "$here" <<'PY'
import base64, json, pathlib, re, sys
d = pathlib.Path (sys.argv [1])
wasi = re.sub (r"^export ", "", (d / "wasi.js").read_text (), flags = re.M)
inline = (wasi + "\nconst WASM = " + json.dumps (base64.b64encode ((d / "main.wasm").read_bytes ()).decode ())
          + ";\nconst SOURCE = " + json.dumps ((d / "main.yr").read_text ()) + ";\n").replace ("</", "<\\/")
(d / "index.html").write_text ((d / "page.html").read_text ().replace ("/* WASI */", inline))
PY
