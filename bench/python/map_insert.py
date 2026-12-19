from _harness import run

_keys = [f"key_{i}" for i in range(100_000)]

def work():
    m = {}
    for i, k in enumerate(_keys):
        m[k] = i
    return len(m)

run(work)
