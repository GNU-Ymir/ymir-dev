"""uv run https-proxy: terminates TLS locally and forwards the bytes to a plain HTTP server, for testing a deployed server over https.

The proxy is a byte pipe: it does not parse HTTP, so the request and response reach the upstream
server unchanged, and keep-alive, chunked bodies and upgrades work as they would without it.

--listen is where clients connect (127.0.0.1:8443 by default), --upstream the plain server it
forwards to (127.0.0.1:8080 by default). Without --cert and --key, a self-signed certificate for
localhost and 127.0.0.1 is generated with openssl into build/https-proxy/ on first use, and clients
must trust it (curl -k, or --cacert build/https-proxy/<names>.crt).

--domain adds a name the certificate is issued for, repeatable, e.g. --domain heimdall.test. The
name must resolve to 127.0.0.1 on the client, for instance with a line in /etc/hosts. A certificate
is generated per set of names, so a new --domain gets a new certificate.

--log prints one line per connection: its client, the bytes sent each way, and how it ended.
"""

import argparse
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
from pathlib import Path

from .common import BUILD, die, say

OUT = BUILD / "https-proxy"
HOSTS = Path("/etc/hosts")
BUFFER = 64 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*")


def endpoint(text: str) -> tuple[str, int]:
    host, sep, port = text.rpartition(":")
    if not sep or not port.isdigit():
        raise argparse.ArgumentTypeError(f"expected HOST:PORT, got {text!r}")
    return host or "127.0.0.1", int(port)


def ensure_hosts(names: list[str]) -> None:
    known = set()
    for line in HOSTS.read_text().splitlines():
        known.update(line.split("#", 1)[0].split()[1:])
    missing = [name for name in names if name not in known]
    if not missing:
        return
    if shutil.which("sudo") is None:
        die(f"add `127.0.0.1 {' '.join(missing)}` to {HOSTS} yourself, sudo is not available")
    say(f"adding {' '.join(missing)} to {HOSTS}, sudo asks for your password")
    line = "".join(f"127.0.0.1 {name}\n" for name in missing)
    result = subprocess.run(["sudo", "tee", "-a", str(HOSTS)], input=line, text=True, stdout=subprocess.DEVNULL)
    if result.returncode != 0:
        die(f"could not add the names to {HOSTS}, add `127.0.0.1 {' '.join(missing)}` yourself")


def self_signed(cert: Path, key: Path, names: list[str]) -> None:
    if shutil.which("openssl") is None:
        die("openssl is needed to generate the certificate, or pass --cert and --key")
    cert.parent.mkdir(parents=True, exist_ok=True)
    say(f"generating a self-signed certificate for {', '.join(names)} in {cert.parent}")
    san = ",".join(["IP:127.0.0.1"] + [f"DNS:{name}" for name in names])
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-keyout", str(key), "-out", str(cert), "-days", "365", "-subj", f"/CN={names[0]}",
         "-addext", f"subjectAltName={san}"],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def pump(src: socket.socket, dst: socket.socket, counter: list) -> None:
    try:
        while data := src.recv(BUFFER):
            dst.sendall(data)
            counter[0] += len(data)
    except OSError:
        pass
    finally:
        # half-close so the other direction can still finish its response
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def serve(client: socket.socket, peer, upstream: tuple[str, int], context: ssl.SSLContext, log: bool) -> None:
    sent = [0]
    received = [0]
    outcome = "closed"
    try:
        tls = context.wrap_socket(client, server_side=True)
    except (ssl.SSLError, OSError) as err:
        client.close()
        if log:
            say(f"{peer[0]}:{peer[1]} handshake failed: {err}")
        return
    try:
        with socket.create_connection(upstream, timeout=10) as back:
            back.settimeout(None)
            up = threading.Thread(target=pump, args=(tls, back, sent), daemon=True)
            up.start()
            pump(back, tls, received)
            up.join()
    except OSError as err:
        outcome = f"upstream failed: {err}"
    finally:
        try:
            tls.close()
        except OSError:
            pass
        if log:
            say(f"{peer[0]}:{peer[1]} {outcome}: {sent[0]} bytes to upstream, {received[0]} bytes back")


def main() -> None:
    p = argparse.ArgumentParser(prog="https-proxy", description=__doc__.splitlines()[0])
    p.add_argument("--listen", type=endpoint, default=("127.0.0.1", 8443), metavar="HOST:PORT")
    p.add_argument("--upstream", type=endpoint, default=("127.0.0.1", 8080), metavar="HOST:PORT")
    p.add_argument("--cert", type=Path, help="PEM certificate, with its chain")
    p.add_argument("--key", type=Path, help="PEM private key of the certificate")
    p.add_argument("--domain", action="append", default=[], metavar="NAME",
                   help="a name the generated certificate is issued for, besides localhost (repeatable)")
    p.add_argument("--no-hosts", action="store_true", help="do not add the --domain names to /etc/hosts")
    p.add_argument("--log", action="store_true", help="print one line per connection")
    args = p.parse_args()

    if (args.cert is None) != (args.key is None):
        die("--cert and --key come together")
    if args.cert is not None and args.domain:
        die("--domain only applies to the generated certificate")
    cert, key = args.cert, args.key
    for name in args.domain:
        if not NAME.fullmatch(name):
            die(f"not a host name: {name!r}")
    if args.domain and not args.no_hosts:
        ensure_hosts([name for name in args.domain if name != "localhost"])
    if cert is None:
        names = ["localhost"] + [name for name in args.domain if name != "localhost"]
        stem = "-".join(names)
        cert, key = OUT / f"{stem}.crt", OUT / f"{stem}.key"
        if not (cert.exists() and key.exists()):
            self_signed(cert, key, names)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        context.load_cert_chain(certfile=cert, keyfile=key)
    except (OSError, ssl.SSLError) as err:
        die(f"cannot load {cert} and {key}: {err}")

    listener = socket.create_server(args.listen)
    host, port = listener.getsockname()[:2]
    say(f"https://{host}:{port} -> http://{args.upstream[0]}:{args.upstream[1]} (certificate {cert})")
    try:
        while True:
            client, peer = listener.accept()
            threading.Thread(target=serve, args=(client, peer, args.upstream, context, args.log), daemon=True).start()
    except KeyboardInterrupt:
        sys.exit(0)
    finally:
        listener.close()
