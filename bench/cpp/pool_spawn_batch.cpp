#include "_harness.hpp"
#include "_pool.hpp"

static void empty_task() {}

static Async<void> spawned() {
    empty_task();
    co_return;
}

int main() {
    const uint64_t tasks = 1000000;
    const uint64_t batch = 1000;
    TaskPool pool(4);
    auto f = [&]() {
        for (uint64_t b = 0; b < tasks / batch; b++) {
            std::vector<Async<void>> values;
            values.reserve(batch);
            for (uint64_t t = 0; t < batch; t++) values.push_back(spawned());
            pool.submit_all(std::move(values));
        }
        pool.join();
    };
    run_bench(f);
    measure(f, tasks);
}
