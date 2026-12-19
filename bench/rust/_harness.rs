use std::time::Instant;

/// Runs `f` 2 times as a warmup, then 21 times, printing the elapsed time of each in ms.
pub fn run_bench<F: FnMut()>(mut f: F) {
    for _ in 0..2 {
        f();
    }
    for _ in 0..21 {
        let t0 = Instant::now();
        f();
        println!("{:.6}", t0.elapsed().as_secs_f64() * 1000.0);
    }
}
