#[path = "_harness.rs"]
mod harness;
use std::collections::HashMap;
use std::hint::black_box;

fn main() {
    let keys: Vec<String> = (0..100_000).map(|i| format!("key_{i}")).collect();
    let mut m: HashMap<&str, i32> = HashMap::new();
    for (i, k) in keys.iter().enumerate() {
        m.insert(k.as_str(), i as i32);
    }
    harness::run_bench(|| {
        let mut total = 0i64;
        for k in &keys {
            total += m[k.as_str()] as i64;
        }
        black_box(total);
    });
}
