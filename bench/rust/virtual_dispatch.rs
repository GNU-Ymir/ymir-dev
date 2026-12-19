#[path = "_harness.rs"]
mod harness;
use std::hint::black_box;

trait Base {
    fn value(&self) -> i32 {
        0
    }
}
struct A;
struct B;
impl Base for A {
    fn value(&self) -> i32 {
        1
    }
}
impl Base for B {
    fn value(&self) -> i32 {
        2
    }
}

fn main() {
    let objs: Vec<Box<dyn Base>> = (0..1000)
        .map(|i| if i % 2 == 0 { Box::new(A) as Box<dyn Base> } else { Box::new(B) as Box<dyn Base> })
        .collect();
    harness::run_bench(|| {
        let mut total = 0i64;
        for _ in 0..1000 {
            for o in &objs {
                total += o.value() as i64;
            }
        }
        black_box(total);
    });
}
