#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

fn build_src() -> String {
    let mut s = String::new();
    for i in 0..30_000 {
        if i != 0 {
            s.push(',');
        }
        s += &i.to_string();
    }
    s
}

fn main() {
    let src = build_src();
    harness::run_bench(|| {
        let mut total = 0i64;
        for tok in src.split(',') {
            total += tok.parse::<i64>().unwrap();
        }
        black_box(total);
    });
}
