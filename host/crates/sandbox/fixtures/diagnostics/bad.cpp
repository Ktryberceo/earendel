#include <numeric>
#include <vector>

int main() {
    std::vector<int> values{1, 2, 3};
    values.push_bak(4);
    return std::accumulate(values.begin(), values.end(), 0) == 10 ? 0 : 1
}
