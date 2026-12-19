#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

fn main() {
    harness::run_bench(|| {
        let mut s: u64 = 0;
        for i in 0..2_000_000u64 {
            s = (s ^ i).wrapping_mul(2654435761);
        }
        black_box(s);
    });
}
