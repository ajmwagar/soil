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
#include <symengine/printers.h>
#include <symengine/simplify.h>
#include <symengine/subs.h>
#include <symengine/symbol.h>

#include <nlohmann/json.hpp>

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <csignal>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <limits>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include <fcntl.h>
#include <poll.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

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

std::string render_latex(const RCP<const Basic> &value, const Limits &limits) {
    std::string text;
    try {
        text = SymEngine::latex(*value);
    } catch (const std::exception &) {
        throw Failure{"invalid"};
    }
    if (text.size() > limits.result_bytes) {
        throw Failure{"limits-exceeded"};
    }
    return text;
}

json exact_outcome(const RCP<const Basic> &value, const Limits &limits) {
    return json{{"expression", render(value, limits)},
                {"latex", render_latex(value, limits)},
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
                {"latex", nullptr},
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

namespace {

constexpr std::uint32_t kDefaultTimeoutMs = 5000;
constexpr std::uint32_t kTimeoutGraceMs = 250;
constexpr std::size_t kWorkerResponseBytes = 4u * 1024u * 1024u;
constexpr std::uint64_t kDefaultWorkerMemoryBytes = 512ull * 1024ull * 1024ull;

json timeout_envelope() {
    // Loam's plugin IPC maps unknown error strings to `unavailable`. A typed
    // timeout is therefore carried in a successful payload and converted by the
    // Wasm adapter into the WIT `timeout` error. No other error uses this shape.
    return json{{"ok", true}, {"payload", {{"typed_error", "timeout"}}}};
}

std::uint32_t requested_timeout(const std::string &line) {
    try {
        auto request = json::parse(line);
        auto payload = request.contains("payload") ? request["payload"]
                       : request.contains("params") ? request["params"] : json::object();
        if (payload.is_object()) {
            Limits limits = limits_from(payload);
            return std::min(kHardTimeoutMs, std::max(1u, limits.timeout_ms));
        }
    } catch (const std::exception &) {
    }
    return kDefaultTimeoutMs;
}

bool write_all(int fd, const std::string &text) {
    std::size_t offset = 0;
    while (offset < text.size()) {
        ssize_t written = ::write(fd, text.data() + offset, text.size() - offset);
        if (written < 0) {
            if (errno == EINTR) {
                continue;
            }
            return false;
        }
        offset += static_cast<std::size_t>(written);
    }
    return true;
}

void set_limit(int resource, rlim_t soft, rlim_t hard) {
    struct rlimit limit {soft, hard};
    ::setrlimit(resource, &limit);
}

void apply_worker_limits(std::uint32_t timeout_ms) {
    // The worker is disposable: one request, one response. CPU is a backstop in
    // addition to the parent's wall-clock deadline. Address space, file size and
    // descriptor limits bound accidental resource growth.
    rlim_t cpu = static_cast<rlim_t>((timeout_ms + 999) / 1000 + 1);
    set_limit(RLIMIT_CPU, cpu, cpu + 1);
    std::uint64_t memory = kDefaultWorkerMemoryBytes;
    if (const char *configured = std::getenv("SYMENGINE_MAX_MEMORY_BYTES")) {
        try {
            memory = std::stoull(configured);
        } catch (const std::exception &) {
        }
    }
    memory = std::max<std::uint64_t>(64ull * 1024ull * 1024ull,
              std::min<std::uint64_t>(2ull * 1024ull * 1024ull * 1024ull, memory));
    set_limit(RLIMIT_AS, static_cast<rlim_t>(memory), static_cast<rlim_t>(memory));
    set_limit(RLIMIT_FSIZE, 4u * 1024u * 1024u, 4u * 1024u * 1024u);
    set_limit(RLIMIT_NOFILE, 64, 64);
}

json process_line(const std::string &line) {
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
        if (method == "stall" && std::getenv("SYMENGINE_TEST_ALLOW_STALL")) {
            // Test-only fault injection, disabled unless the caller explicitly
            // opts in. It exercises the preemptive worker timeout.
            std::uint32_t ms = payload.value("ms", 10000u);
            ::usleep(static_cast<useconds_t>(std::min(ms, 60000u)) * 1000u);
            return json{{"ok", true}, {"payload", {{"stalled_ms", ms}}}};
        }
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
        return json{{"ok", true}, {"payload", result}};
    } catch (const Failure &error) {
        return failure(error.error);
    } catch (const std::exception &) {
        return failure("invalid");
    } catch (...) {
        return failure("unavailable");
    }
}

std::string run_isolated(const std::string &line) {
    const std::uint32_t timeout_ms = requested_timeout(line);
    int fds[2];
    if (::pipe(fds) != 0) {
        return failure("io").dump();
    }
    pid_t child = ::fork();
    if (child < 0) {
        ::close(fds[0]);
        ::close(fds[1]);
        return failure("unavailable").dump();
    }
    if (child == 0) {
        ::close(fds[0]);
        apply_worker_limits(timeout_ms);
        std::string response = process_line(line).dump() + "\n";
        if (!write_all(fds[1], response)) {
            _exit(3);
        }
        ::close(fds[1]);
        _exit(0);
    }

    ::close(fds[1]);
    const auto deadline = std::chrono::steady_clock::now()
                        + std::chrono::milliseconds(timeout_ms);
    std::string response;
    bool timed_out = false;
    bool overflow = false;
    struct pollfd descriptor {fds[0], POLLIN, 0};
    while (true) {
        auto remaining = std::chrono::duration_cast<std::chrono::milliseconds>(
            deadline - std::chrono::steady_clock::now()).count();
        if (remaining <= 0) {
            timed_out = true;
            break;
        }
        int ready = ::poll(&descriptor, 1, static_cast<int>(std::min<long long>(remaining, 250)));
        if (ready < 0) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        if (ready == 0) {
            continue;
        }
        char buffer[65536];
        ssize_t count = ::read(fds[0], buffer, sizeof(buffer));
        if (count < 0) {
            if (errno == EINTR) {
                continue;
            }
            break;
        }
        if (count == 0) {
            break;
        }
        if (response.size() + static_cast<std::size_t>(count) > kWorkerResponseBytes) {
            overflow = true;
            break;
        }
        response.append(buffer, static_cast<std::size_t>(count));
    }
    ::close(fds[0]);
    if (timed_out || overflow) {
        ::kill(child, SIGKILL);
    }
    int status = 0;
    while (::waitpid(child, &status, 0) < 0 && errno == EINTR) {
    }
    if (timed_out) {
        return timeout_envelope().dump();
    }
    if (overflow) {
        return failure("limits-exceeded").dump();
    }
    if (WIFSIGNALED(status)) {
        // RLIMIT_AS/CPU failures arrive here rather than as a JSON response.
        return failure("limits-exceeded").dump();
    }
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0 || response.empty()) {
        return failure("unavailable").dump();
    }
    while (!response.empty() && (response.back() == '\n' || response.back() == '\r')) {
        response.pop_back();
    }
    return response;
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
        std::cout << run_isolated(line) << '\n' << std::flush;
    }
    return 0;
}
