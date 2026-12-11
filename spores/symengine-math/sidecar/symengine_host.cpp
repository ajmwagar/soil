// SPDX-License-Identifier: MIT
//
// Native sidecar for the fpl:symbolic/math plugin. It owns the C++ SymEngine
// implementation behind the canonical loam:plugin/ipc line-delimited JSON
// boundary. The Wasm adapter is the only caller; this process never exposes a
// socket, a path, or host authority.

#include <symengine/add.h>
#include <symengine/basic.h>
#include <symengine/derivative.h>
#include <symengine/eval_double.h>
#include <symengine/mul.h>
#include <symengine/parser.h>
#include <symengine/simplify.h>
#include <symengine/subs.h>
#include <symengine/symbol.h>

#include <nlohmann/json.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>
#include <map>
#include <sstream>
#include <string>
#include <vector>

using nlohmann::json;
using SymEngine::Basic;
using SymEngine::RCP;
using SymEngine::Symbol;
using SymEngine::symbol;

namespace {

constexpr std::size_t kHardLineBytes = 4u * 1024u * 1024u;
constexpr std::uint32_t kHardExpressionBytes = 65536;
constexpr std::uint32_t kHardResultBytes = 1024u * 1024u;
constexpr std::uint32_t kHardTerms = 10000;
constexpr std::uint32_t kHardTimeoutMs = 30000;
constexpr std::uint32_t kHardSamples = 4096;

struct Limits {
    std::uint32_t expression_bytes = 4096;
    std::uint32_t result_bytes = 65536;
    std::uint32_t terms = 512;
    std::uint32_t timeout_ms = 5000;
};

struct Failure {
    std::string error;
};

json failure(const std::string &error) {
    return json{{"ok", false}, {"error", error}};
}

std::uint32_t get_u32(const json &object, const char *key, std::uint32_t fallback) {
    auto it = object.find(key);
    if (it == object.end() || !it->is_number_unsigned()) {
        return fallback;
    }
    return it->get<std::uint32_t>();
}

Limits limits_from(const json &payload) {
    Limits limits;
    auto it = payload.find("limits");
    if (it == payload.end() || !it->is_object()) {
        return limits;
    }
    limits.expression_bytes = std::min(kHardExpressionBytes,
        std::max(1u, get_u32(*it, "max_expression_bytes", limits.expression_bytes)));
    limits.result_bytes = std::min(kHardResultBytes,
        std::max(1u, get_u32(*it, "max_result_bytes", limits.result_bytes)));
    limits.terms = std::min(kHardTerms,
        std::max(1u, get_u32(*it, "max_terms", limits.terms)));
    limits.timeout_ms = std::min(kHardTimeoutMs,
        std::max(1u, get_u32(*it, "timeout_ms", limits.timeout_ms)));
    return limits;
}

bool valid_identifier(const std::string &name) {
    if (name.empty() || name.size() > 64) {
        return false;
    }
    auto alpha = [](unsigned char c) {
        return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
    };
    auto alnum = [&](unsigned char c) { return alpha(c) || (c >= '0' && c <= '9'); };
    if (!alpha(static_cast<unsigned char>(name[0]))) {
        return false;
    }
    for (unsigned char c : name) {
        if (!alnum(c)) {
            return false;
        }
    }
    return true;
}

std::string require_string(const json &payload, const char *key) {
    auto it = payload.find(key);
    if (it == payload.end() || !it->is_string()) {
        throw Failure{"invalid"};
    }
    return it->get<std::string>();
}

RCP<const Basic> parse_expression(const std::string &text, const Limits &limits) {
    if (text.empty() || text.size() > limits.expression_bytes) {
        throw Failure{"limits-exceeded"};
    }
    try {
        auto value = SymEngine::parse(text);
        if (value.is_null()) {
            throw Failure{"invalid"};
        }
        return value;
    } catch (const Failure &) {
        throw;
    } catch (const std::exception &) {
        throw Failure{"invalid"};
    }
}

std::uint64_t term_count(const RCP<const Basic> &value) {
    if (value.is_null()) {
        return 0;
    }
    std::uint64_t total = 0;
    if (SymEngine::is_a<SymEngine::Add>(*value) || SymEngine::is_a<SymEngine::Mul>(*value)) {
        for (const auto &arg : value->get_args()) {
            total += std::max<std::uint64_t>(1, term_count(arg));
        }
        return total;
    }
    return 1;
}

std::string render(const RCP<const Basic> &value, const Limits &limits) {
    std::string text;
    try {
        text = value->__str__();
    } catch (const std::exception &) {
        throw Failure{"invalid"};
    }
    if (text.size() > limits.result_bytes || term_count(value) > limits.terms) {
        throw Failure{"limits-exceeded"};
    }
    return text;
}

json exact_outcome(const RCP<const Basic> &value, const Limits &limits) {
    return json{{"expression", render(value, limits)},
                {"precision", "exact"},
                {"numeric", nullptr}};
}

void check_timeout(std::chrono::steady_clock::time_point started, const Limits &limits) {
    auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now() - started).count();
    if (elapsed > static_cast<long long>(limits.timeout_ms)) {
        throw Failure{"limits-exceeded"};
    }
}

json derivative(const json &payload, const Limits &limits,
                std::chrono::steady_clock::time_point started) {
    auto expression = parse_expression(require_string(payload, "expression"), limits);
    auto variable = require_string(payload, "variable");
    if (!valid_identifier(variable)) {
        throw Failure{"invalid"};
    }
    check_timeout(started, limits);
    auto result = SymEngine::diff(expression, symbol(variable));
    check_timeout(started, limits);
    return exact_outcome(result, limits);
}

json simplify(const json &payload, const Limits &limits,
              std::chrono::steady_clock::time_point started) {
    auto expression = parse_expression(require_string(payload, "expression"), limits);
    check_timeout(started, limits);
    auto result = SymEngine::simplify(expression);
    check_timeout(started, limits);
    return exact_outcome(result, limits);
}

json substitute(const json &payload, const Limits &limits,
                std::chrono::steady_clock::time_point started) {
    auto expression = parse_expression(require_string(payload, "expression"), limits);
    auto variable = require_string(payload, "variable");
    if (!valid_identifier(variable)) {
        throw Failure{"invalid"};
    }
    auto replacement = parse_expression(require_string(payload, "replacement"), limits);
    check_timeout(started, limits);
    SymEngine::map_basic_basic mapping;
    mapping[symbol(variable)] = replacement;
    auto result = expression->subs(mapping);
    check_timeout(started, limits);
    return exact_outcome(result, limits);
}

json evaluate(const json &payload, const Limits &limits,
              std::chrono::steady_clock::time_point started) {
    auto expression = parse_expression(require_string(payload, "expression"), limits);
    auto it = payload.find("assignments");
    if (it == payload.end() || !it->is_array()) {
        throw Failure{"invalid"};
    }
    SymEngine::umap_basic_double assignments;
    for (const auto &item : *it) {
        if (!item.is_object()) {
            throw Failure{"invalid"};
        }
        auto name = item.value("name", std::string{});
        auto value_it = item.find("value");
        if (!valid_identifier(name) || value_it == item.end() || !value_it->is_number()) {
            throw Failure{"invalid"};
        }
        double value = value_it->get<double>();
        if (!std::isfinite(value)) {
            throw Failure{"invalid"};
        }
        assignments[symbol(name)] = value;
    }
    check_timeout(started, limits);
    double value = SymEngine::eval_double(*expression, assignments);
    check_timeout(started, limits);
    if (!std::isfinite(value)) {
        throw Failure{"invalid"};
    }
    std::ostringstream text;
    text.precision(17);
    text << value;
    return json{{"expression", text.str()},
                {"precision", "approximate"},
                {"numeric", value}};
}

json sample(const json &payload, const Limits &limits,
            std::chrono::steady_clock::time_point started) {
    auto expression = parse_expression(require_string(payload, "expression"), limits);
    auto variable = require_string(payload, "variable");
    if (!valid_identifier(variable)) {
        throw Failure{"invalid"};
    }
    auto start_it = payload.find("start");
    auto end_it = payload.find("end");
    auto count_it = payload.find("count");
    if (start_it == payload.end() || end_it == payload.end() || count_it == payload.end()
        || !start_it->is_number() || !end_it->is_number() || !count_it->is_number_unsigned()) {
        throw Failure{"invalid"};
    }
    double start = start_it->get<double>();
    double end = end_it->get<double>();
    std::uint32_t count = std::min(kHardSamples, count_it->get<std::uint32_t>());
    if (!std::isfinite(start) || !std::isfinite(end) || count < 2 || count > limits.terms * 16u) {
        throw Failure{"invalid"};
    }
    auto sym = symbol(variable);
    json samples = json::array();
    for (std::uint32_t i = 0; i < count; ++i) {
        check_timeout(started, limits);
        double t = count == 1 ? start : start + (end - start) * i / (count - 1);
        SymEngine::umap_basic_double assignments;
        assignments[sym] = t;
        double y = SymEngine::eval_double(*expression, assignments);
        if (!std::isfinite(y)) {
            throw Failure{"invalid"};
        }
        samples.push_back(json{{"x", t}, {"y", y}});
    }
    return samples;
}

}  // namespace

int main() {
    std::ios::sync_with_stdio(false);
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty()) {
            continue;
        }
        if (line.size() > kHardLineBytes) {
            std::cout << failure("invalid").dump() << '\n' << std::flush;
            continue;
        }
        auto started = std::chrono::steady_clock::now();
        try {
            json request = json::parse(line);
            if (!request.is_object() || !request.contains("method")
                || !request["method"].is_string()) {
                throw Failure{"invalid"};
            }
            std::string method = request["method"].get<std::string>();
            json payload = request.contains("payload") ? request["payload"]
                          : request.contains("params") ? request["params"]
                          : json::object();
            if (!payload.is_object()) {
                payload = json::object();
            }
            Limits limits = limits_from(payload);
            json result;
            if (method == "derivative") {
                result = derivative(payload, limits, started);
            } else if (method == "simplify") {
                result = simplify(payload, limits, started);
            } else if (method == "substitute") {
                result = substitute(payload, limits, started);
            } else if (method == "evaluate") {
                result = evaluate(payload, limits, started);
            } else if (method == "sample") {
                result = sample(payload, limits, started);
            } else {
                throw Failure{"invalid"};
            }
            std::cout << json{{"ok", true}, {"payload", result}}.dump() << '\n' << std::flush;
        } catch (const Failure &error) {
            std::cout << failure(error.error).dump() << '\n' << std::flush;
        } catch (const std::exception &) {
            std::cout << failure("invalid").dump() << '\n' << std::flush;
        } catch (...) {
            std::cout << failure("unavailable").dump() << '\n' << std::flush;
        }
    }
    return 0;
}
