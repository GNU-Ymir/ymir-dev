#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;
use std::thread;

fn main() {
    let n = 2_000_000usize;
    let data: Vec<i64> = (0..n as i64).collect();
    harness::run_bench(|| {
        let chunk = n / 4;
        let total: i64 = thread::scope(|s| {
            let handles: Vec<_> = (0..4)
                .map(|t| {
                    let part = &data[t * chunk..(t + 1) * chunk];
                    s.spawn(move || part.iter().sum::<i64>())
                })
                .collect();
            handles.into_iter().map(|h| h.join().unwrap()).sum()
        });
        black_box(total);
    });
}
