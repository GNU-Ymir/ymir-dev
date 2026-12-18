# A Ymir program in a web page

`main.yr` draws the Mandelbrot set as text. `build.sh` compiles it for wasm32-wasip1 with the
preview brokkr (`uv run preview --wasm` first), and makes `index.html` of `page.html`, inlining
`wasi.js`, the module in base64 and the source: a page that loads nothing, so it opens from disk.
`wasi.js` is a WASI shim that passes the form as arguments, shows stdout as the picture and stderr
in the status line.

```sh
./build.sh
firefox index.html
```

Click the picture to zoom in, shift-click to zoom out. The form takes its values from the query
string too (`?cx=-0.7436&cy=0.1318&scale=0.00002&iter=1500`). The program needs WebAssembly's
exceptions (exnref): Firefox 131 and later.
