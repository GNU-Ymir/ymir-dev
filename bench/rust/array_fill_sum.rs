#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

fn main() {
    harness::run_bench(|| {
        let n = 500_000usize;
        let mut a = vec![0i64; n];
        for i in 0..n {
            a[i] = i as i64 * 2;
        }
        let s: i64 = a.iter().sum();
        black_box(s);
    });
}
