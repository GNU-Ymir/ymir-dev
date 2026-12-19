#include "_harness.hpp"
#include <unordered_map>
#include <string>
#include <string_view>
#include <vector>
#include <cstdint>

static const std::vector<std::string> keys = [] {
    std::vector<std::string> k;
    for (int i = 0; i < 100000; i++) k.push_back("key_" + std::to_string(i));
    return k;
}();

static const std::unordered_map<std::string_view, int> m = [] {
    std::unordered_map<std::string_view, int> m;
    for (int i = 0; i < 100000; i++) m[keys[i]] = i;
    return m;
}();

int main() {
    volatile int64_t sink;
    run_bench([&]() {
        int64_t total = 0;
        for (const auto& k : keys) {
            total += m.at(k);
        }
        sink = total;
    });
}
