#ifndef WATER_CORE_TEST_HARNESS_H
#define WATER_CORE_TEST_HARNESS_H

#include <cmath>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <sstream>
#include <string>
#include <type_traits>
#include <vector>

namespace water_core_test {

template <typename T>
inline void streamValue(std::ostringstream& oss, const T& val) {
    if constexpr (std::is_enum_v<T>) {
        oss << static_cast<std::int64_t>(static_cast<std::underlying_type_t<T>>(val));
    } else {
        oss << val;
    }
}

struct TestContext {
    std::size_t failures = 0U;
    std::vector<std::string> messages;

    void addFailure(const char* file, int line, const std::string& msg) {
        ++failures;
        std::ostringstream oss;
        oss << file << ":" << line << ": " << msg;
        messages.push_back(oss.str());
    }
};

struct TestCase {
    std::string suite;
    std::string name;
    void (*fn)(TestContext&);
};

inline std::vector<TestCase>& testRegistry() {
    static std::vector<TestCase> registry;
    return registry;
}

struct TestRegistrar {
    TestRegistrar(const char* suite, const char* name, void (*fn)(TestContext&)) {
        testRegistry().push_back(TestCase{suite, name, fn});
    }
};

template <typename A, typename B>
inline void expectEqImpl(TestContext& ctx,
                         const char* file,
                         int line,
                         const char* exprA,
                         const char* exprB,
                         const A& a,
                         const B& b) {
    if (!(a == b)) {
        std::ostringstream oss;
        oss << "EXPECT_EQ(" << exprA << ", " << exprB << ") failed: [";
        streamValue(oss, a);
        oss << "] != [";
        streamValue(oss, b);
        oss << "]";
        ctx.addFailure(file, line, oss.str());
    }
}

template <typename A, typename B>
inline void expectNeImpl(TestContext& ctx,
                         const char* file,
                         int line,
                         const char* exprA,
                         const char* exprB,
                         const A& a,
                         const B& b) {
    if (!(a != b)) {
        std::ostringstream oss;
        oss << "EXPECT_NE(" << exprA << ", " << exprB << ") failed: both equal [";
        streamValue(oss, a);
        oss << "]";
        ctx.addFailure(file, line, oss.str());
    }
}

inline void expectNearImpl(TestContext& ctx,
                           const char* file,
                           int line,
                           const char* exprA,
                           const char* exprB,
                           double a,
                           double b,
                           double tol) {
    if (!std::isfinite(a) || !std::isfinite(b) || std::fabs(a - b) > tol) {
        std::ostringstream oss;
        oss << "EXPECT_NEAR(" << exprA << ", " << exprB << ", " << tol
            << ") failed: [" << a << "] vs [" << b << "]";
        ctx.addFailure(file, line, oss.str());
    }
}

}  // namespace water_core_test

#define TEST_CASE(Suite, Name)                                                       \
    static void Suite##_##Name##_impl(water_core_test::TestContext& ctx);            \
    static water_core_test::TestRegistrar Suite##_##Name##_reg(                      \
        #Suite, #Name, &Suite##_##Name##_impl);                                      \
    static void Suite##_##Name##_impl(water_core_test::TestContext& ctx)

#define EXPECT_TRUE(cond)                                                            \
    do {                                                                             \
        if (!(cond)) {                                                               \
            ctx.addFailure(__FILE__, __LINE__,                                       \
                           std::string("EXPECT_TRUE(") + #cond + ") failed");        \
        }                                                                            \
    } while (false)

#define EXPECT_FALSE(cond)                                                           \
    do {                                                                             \
        if ((cond)) {                                                                \
            ctx.addFailure(__FILE__, __LINE__,                                       \
                           std::string("EXPECT_FALSE(") + #cond + ") failed");       \
        }                                                                            \
    } while (false)

#define EXPECT_EQ(a, b)                                                              \
    water_core_test::expectEqImpl(ctx, __FILE__, __LINE__, #a, #b, (a), (b))

#define EXPECT_NE(a, b)                                                              \
    water_core_test::expectNeImpl(ctx, __FILE__, __LINE__, #a, #b, (a), (b))

#define EXPECT_NEAR(a, b, tol)                                                       \
    water_core_test::expectNearImpl(ctx, __FILE__, __LINE__, #a, #b,                 \
                                    static_cast<double>(a),                          \
                                    static_cast<double>(b),                          \
                                    static_cast<double>(tol))

#define EXPECT_LT(a, b)                                                              \
    do {                                                                             \
        if (!((a) < (b))) {                                                          \
            std::ostringstream oss;                                                  \
            oss << "EXPECT_LT(" << #a << ", " << #b << ") failed: "                  \
                << (a) << " >= " << (b);                                             \
            ctx.addFailure(__FILE__, __LINE__, oss.str());                           \
        }                                                                            \
    } while (false)

#define EXPECT_LE(a, b)                                                              \
    do {                                                                             \
        if (!((a) <= (b))) {                                                         \
            std::ostringstream oss;                                                  \
            oss << "EXPECT_LE(" << #a << ", " << #b << ") failed: "                  \
                << (a) << " > " << (b);                                              \
            ctx.addFailure(__FILE__, __LINE__, oss.str());                           \
        }                                                                            \
    } while (false)

#define EXPECT_GT(a, b)                                                              \
    do {                                                                             \
        if (!((a) > (b))) {                                                          \
            std::ostringstream oss;                                                  \
            oss << "EXPECT_GT(" << #a << ", " << #b << ") failed: "                  \
                << (a) << " <= " << (b);                                             \
            ctx.addFailure(__FILE__, __LINE__, oss.str());                           \
        }                                                                            \
    } while (false)

#define EXPECT_GE(a, b)                                                              \
    do {                                                                             \
        if (!((a) >= (b))) {                                                         \
            std::ostringstream oss;                                                  \
            oss << "EXPECT_GE(" << #a << ", " << #b << ") failed: "                  \
                << (a) << " < " << (b);                                              \
            ctx.addFailure(__FILE__, __LINE__, oss.str());                           \
        }                                                                            \
    } while (false)

#define FAIL_MSG(msg)                                                                \
    ctx.addFailure(__FILE__, __LINE__, (msg))

#endif  // WATER_CORE_TEST_HARNESS_H
