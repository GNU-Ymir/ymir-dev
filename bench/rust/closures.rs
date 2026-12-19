#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

fn main() {
    let data: Vec<i64> = (0..500_000).collect();
    harness::run_bench(|| {
        let f = |x: i64| x * x + 1;
        let mut total = 0i64;
        for &v in &data {
            total += f(v);
        }
        black_box(total);
    });
}
