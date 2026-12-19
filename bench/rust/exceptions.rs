#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;
use std::panic;

struct MyError;

fn main() {
    // The default hook prints every panic: a thrown C++ exception prints nothing
    panic::set_hook(Box::new(|_| {}));
    harness::run_bench(|| {
        let mut total = 0i64;
        for _ in 0..20_000 {
            if let Err(e) = panic::catch_unwind(|| panic::panic_any(MyError)) {
                if e.is::<MyError>() {
                    total += 1;
                }
            }
        }
        black_box(total);
    });
}
