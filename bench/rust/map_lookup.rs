#[path = "_harness.rs"]
mod harness;
use std::collections::HashMap;
use std::hint::black_box;

fn main() {
    let mut m: HashMap<String, i32> = HashMap::new();
    for i in 0..100_000 {
        m.insert("key_".to_string() + &i.to_string(), i);
    }
    harness::run_bench(|| {
        let mut total = 0i64;
        for i in 0..100_000 {
            total += m[&("key_".to_string() + &i.to_string())] as i64;
        }
        black_box(total);
    });
}
