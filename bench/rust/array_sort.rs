#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

fn lcg_array(n: usize, seed: u64) -> Vec<i64> {
    let mut x = seed;
    (0..n)
        .map(|_| {
            x = x.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            (x % 1_000_000) as i64
        })
        .collect()
}

fn main() {
    harness::run_bench(|| {
        let mut a = lcg_array(50_000, 12345);
        a.sort_unstable();
        black_box(a[0]);
    });
}
