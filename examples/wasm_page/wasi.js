// The part of wasi_snapshot_preview1 a Ymir program needs to run in a browser: arguments, environment, clocks,
// stdout and stderr handed to callbacks, and proc_exit. Every other import answers ENOSYS.

const ESUCCESS = 0, EBADF = 8, EINVAL = 28, ENOSYS = 52, ESPIPE = 70;

export class WasiExit extends Error {
    constructor (code) { super (`exit ${code}`); this.code = code; }
}

export class Wasi {
    constructor ({ args = [], env = {}, stdout = () => {}, stderr = () => {} } = {}) {
        const enc = new TextEncoder ();
        this.args = args.map (a => enc.encode (a + "\0"));
        this.env = Object.entries (env).map (([k, v]) => enc.encode (`${k}=${v}\0`));
        this.out = { 1: [stdout, new TextDecoder ()], 2: [stderr, new TextDecoder ()] };
        this.memory = null;
    }

    // Runs the _start of an instance, and returns its exit status
    start (instance) {
        this.memory = instance.exports.memory;
        try {
            instance.exports._start ();
            return 0;
        } catch (e) {
            if (e instanceof WasiExit) return e.code;
            throw e;
        } finally {
            for (const [write, dec] of Object.values (this.out)) write (dec.decode ());
        }
    }

    get imports () {
        const impl = {
            args_sizes_get: (argc, size) => this.sizes (this.args, argc, size),
            args_get: (argv, buf) => this.strings (this.args, argv, buf),
            environ_sizes_get: (count, size) => this.sizes (this.env, count, size),
            environ_get: (envp, buf) => this.strings (this.env, envp, buf),

            clock_time_get: (id, _precision, time) => {
                const ns = id === 0 ? BigInt (Date.now ()) * 1000000n
                                    : BigInt (Math.round ((performance.timeOrigin + performance.now ()) * 1e6));
                this.view ().setBigUint64 (time, ns, true);
                return ESUCCESS;
            },
            clock_res_get: (_id, res) => { this.view ().setBigUint64 (res, 1000n, true); return ESUCCESS; },

            random_get: (buf, len) => {
                crypto.getRandomValues (new Uint8Array (this.memory.buffer, buf, len));
                return ESUCCESS;
            },

            fd_write: (fd, iovs, count, written) => {
                const sink = this.out [fd];
                if (!sink) return EBADF;
                const view = this.view ();
                let total = 0;
                for (let i = 0; i < count; i++) {
                    const ptr = view.getUint32 (iovs + i * 8, true), len = view.getUint32 (iovs + i * 8 + 4, true);
                    sink [0] (sink [1].decode (new Uint8Array (this.memory.buffer, ptr, len), { stream: true }));
                    total += len;
                }
                view.setUint32 (written, total, true);
                return ESUCCESS;
            },

            fd_fdstat_get: (fd, stat) => {
                if (fd > 2) return EBADF;
                const view = this.view ();
                view.setUint8 (stat, 2);                 // a character device
                view.setUint16 (stat + 2, 0, true);
                view.setBigUint64 (stat + 8, 0xffffffffn, true);
                view.setBigUint64 (stat + 16, 0n, true);
                return ESUCCESS;
            },
            fd_close: fd => fd <= 2 ? ESUCCESS : EBADF,
            fd_seek: fd => fd <= 2 ? ESPIPE : EBADF,
            fd_prestat_get: () => EBADF,                 // no directory is preopened
            fd_prestat_dir_name: () => EINVAL,
            fd_read: (fd, _iovs, _count, read) => {
                if (fd !== 0) return EBADF;
                this.view ().setUint32 (read, 0, true);  // stdin is empty
                return ESUCCESS;
            },

            poll_oneoff: () => ENOSYS,
            sched_yield: () => ESUCCESS,
            proc_exit: code => { throw new WasiExit (code); },
        };
        const fallback = new Proxy (impl, {
            get: (target, name) => target [name] ?? (() => ENOSYS),
        });
        return { wasi_snapshot_preview1: fallback };
    }

    view () { return new DataView (this.memory.buffer); }

    sizes (list, count, size) {
        const view = this.view ();
        view.setUint32 (count, list.length, true);
        view.setUint32 (size, list.reduce ((n, s) => n + s.length, 0), true);
        return ESUCCESS;
    }

    strings (list, ptrs, buf) {
        const view = this.view (), mem = new Uint8Array (this.memory.buffer);
        list.forEach ((s, i) => {
            view.setUint32 (ptrs + i * 4, buf, true);
            mem.set (s, buf);
            buf += s.length;
        });
        return ESUCCESS;
    }
}
