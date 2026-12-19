#[path = "_harness.rs"]
mod harness;
use std::collections::HashMap;
use std::hint::black_box;

fn main() {
    harness::run_bench(|| {
        let mut m: HashMap<String, i32> = HashMap::new();
        for i in 0..100_000 {
            m.insert("key_".to_string() + &i.to_string(), i);
        }
        black_box(m.len());
    });
}
