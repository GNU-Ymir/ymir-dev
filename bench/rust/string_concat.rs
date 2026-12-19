#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

fn main() {
    harness::run_bench(|| {
        let mut s = String::new();
        for i in 0..20_000 {
            s += &("tok".to_string() + &i.to_string() + "_");
        }
        black_box(s.len());
    });
}
