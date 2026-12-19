#include "_harness.hpp"
#include <unordered_map>
#include <string>
#include <string_view>
#include <vector>

int main() {
    std::vector<std::string> keys;
    for (int i = 0; i < 100000; i++) keys.push_back("key_" + std::to_string(i));
    volatile size_t sink;
    run_bench([&]() {
        std::unordered_map<std::string_view, int> m;
        for (int i = 0; i < 100000; i++) {
            m[keys[i]] = i;
        }
        sink = m.size();
    });
}
