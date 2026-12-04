#pragma once

#include <cmath>
#include <cstdint>
#include <iomanip>
#include <sstream>
#include <string>

#include "E2eHalMocks.h"

namespace e2e_json {

inline std::string escape(const std::string& s) {
    std::ostringstream oss;
    for (unsigned char c : s) {
        switch (c) {
            case '"': oss << "\\\""; break;
            case '\\': oss << "\\\\"; break;
            case '\n': oss << "\\n"; break;
            case '\r': oss << "\\r"; break;
            case '\t': oss << "\\t"; break;
            default:
                if (c < 0x20) {
                    oss << "\\u" << std::hex << std::setw(4) << std::setfill('0') << static_cast<int>(c) << std::dec;
                } else {
                    oss << static_cast<char>(c);
                }
        }
    }
    return oss.str();
}

inline std::string fmtFloat(double v) {
    if (!std::isfinite(v)) {
        return "null";
    }
    std::ostringstream oss;
    oss << std::fixed << std::setprecision(4) << v;
    return oss.str();
}

inline std::string fmtBool(bool b) {
    return b ? "true" : "false";
}

inline std::string emitEventsArray(const std::vector<e2e_mocks::E2eEvent>& events) {
    std::ostringstream oss;
    oss << "[";
    for (size_t i = 0; i < events.size(); ++i) {
        const auto& e = events[i];
        if (i > 0) oss << ",";
        oss << "{\"seq\":" << e.seq
            << ",\"tMs\":" << e.tMs
            << ",\"actor\":\"" << escape(e.actor) << "\""
            << ",\"op\":\"" << escape(e.op) << "\""
            << ",\"arg1\":" << e.arg1
            << ",\"arg2\":" << e.arg2
            << "}";
    }
    oss << "]";
    return oss.str();
}

} // namespace e2e_json
