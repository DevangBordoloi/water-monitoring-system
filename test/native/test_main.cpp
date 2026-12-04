#include "TestHarness.h"

#include <iostream>
#include <string>

int main(int argc, char** argv) {
    std::string suiteFilter;
    std::string nameFilter;
    bool listOnly = false;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--suite" && (i + 1) < argc) {
            suiteFilter = argv[++i];
        } else if (arg == "--filter" && (i + 1) < argc) {
            nameFilter = argv[++i];
        } else if (arg == "--list") {
            listOnly = true;
        }
    }

    const auto& tests = water_core_test::testRegistry();
    std::size_t matched = 0U;
    std::size_t failedTests = 0U;

    for (const auto& tc : tests) {
        if (!suiteFilter.empty() && tc.suite != suiteFilter) {
            continue;
        }
        if (!nameFilter.empty() &&
            (tc.suite + "." + tc.name).find(nameFilter) == std::string::npos) {
            continue;
        }
        ++matched;
        if (listOnly) {
            std::cout << tc.suite << "." << tc.name << "\n";
            continue;
        }

        std::cout << "[ RUN      ] " << tc.suite << "." << tc.name << "\n";
        water_core_test::TestContext ctx{};
        tc.fn(ctx);
        if (ctx.failures == 0U) {
            std::cout << "[     PASS ] " << tc.suite << "." << tc.name << "\n";
        } else {
            ++failedTests;
            std::cout << "[     FAIL ] " << tc.suite << "." << tc.name << "\n";
            for (const auto& msg : ctx.messages) {
                std::cout << "  " << msg << "\n";
            }
        }
    }

    if (listOnly) {
        return (matched > 0U) ? 0 : 1;
    }

    if (matched == 0U) {
        std::cerr << "No tests matched filter.\n";
        return 1;
    }

    std::cout << "[ SUMMARY  ] " << (matched - failedTests) << "/" << matched
              << " tests passed.\n";
    return (failedTests == 0U) ? 0 : 1;
}
