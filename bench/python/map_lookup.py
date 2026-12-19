from _harness import run

_keys = [f"key_{i}" for i in range(100_000)]
_m = {k: i for i, k in enumerate(_keys)}

def work():
    total = 0
    for k in _keys:
        total += _m[k]
    return total

run(work)
