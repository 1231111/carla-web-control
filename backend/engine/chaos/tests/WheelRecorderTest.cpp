// Synthetic unit and wire fixtures. No CARLA, Unreal or measured road data.
#include "../AwHilWheelJson.h"
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <limits>

namespace {
using Buffer = AwHil::Recorder<unsigned, 2>;
using Sample = AwHil::Wheel<unsigned>;
using AwHil::Stage;
constexpr char Id[] = "0123456789abcdef0123456789abcdef";
constexpr double Dt = 0.01f;
int ego, other;

void require(bool result, int line) {
    if (!result) {
        std::cerr << "WheelRecorderTest.cpp failed at line " << line << '\n';
        std::exit(1);
    }
}
#define REQUIRE(expr) require((expr), __LINE__)

Sample sample() {
    Sample w;
    w.contact = w.hit = true;
    w.material = 1;
    w.fx = -100.125;
    w.load = 1500;
    w.friction = .75;
    w.radius = 30;
    w.omega = 3;
    w.speed = 100;
    return w;
}

void controls() {
    Buffer b;
    unsigned count = 0;
    REQUIRE(!b.Begin(&ego, 0, Dt));
    b.Add(0, Dt, sample());
    b.End();
    REQUIRE(b.State() == Stage::Idle && !b.Read(count));
    REQUIRE(!b.Arm(nullptr, 2) && !b.Arm(&ego, 1) && !b.Arm(&ego, 3));
    REQUIRE(b.Arm(&ego, 2) && !b.Arm(&other, 2));
    REQUIRE(!b.Begin(&other, 0, Dt) && b.Begin(&ego, 0, Dt));
    b.End(); // Asleep before the first sample.
    REQUIRE(b.State() == Stage::Armed);
    for (unsigned i = 0; i < 2; ++i) {
        REQUIRE(b.Begin(&ego, i * Dt, Dt));
        REQUIRE(!b.Begin(&other, i * Dt, Dt));
        for (unsigned j : {2u, 1u, 3u, 0u}) b.Add(j, Dt, sample());
        REQUIRE(!b.Read(count));
        b.End();
    }
    REQUIRE(!b.Begin(&ego, 2 * Dt, Dt) && !b.Arm(&ego, 2));
    const auto* steps = b.Read(count);
    REQUIRE(steps && count == 2 && steps[1].wheels[3].fx == -100.125);
    std::string out;
    auto resolve = [](unsigned) { return "/Game/Test"; };
    REQUIRE(!AwHil::Encode(b, "bad", 1, 2, resolve, out));
    REQUIRE(!AwHil::Encode(b, Id, 1, 0, resolve, out));
    REQUIRE(!AwHil::Encode(b, Id, 1, 2, [](unsigned) { return "/bad\npath"; }, out));
    REQUIRE(!AwHil::Encode(b, Id, 1, 2, [](unsigned) { return std::string(1025, 'a'); }, out));
}

void faults() {
    constexpr auto nan = std::numeric_limits<double>::quiet_NaN();
    constexpr auto inf = std::numeric_limits<double>::infinity();
    for (double dt : {0., -1., nan, inf}) {
        Buffer b;
        REQUIRE(b.Arm(&ego, 2) && !b.Begin(&ego, 0, dt) && b.State() == Stage::Invalid);
    }
    for (int fault = 0; fault < 12; ++fault) {
        Buffer b;
        REQUIRE(b.Arm(&ego, 2) && b.Begin(&ego, 0, Dt));
        for (unsigned j = 0; j < 4; ++j) b.Add(j, Dt, sample());
        b.End();
        if (fault == 0) REQUIRE(!b.Begin(&ego, 0, Dt));
        else {
            REQUIRE(b.Begin(&ego, Dt, Dt));
            Sample w = sample();
            switch (fault) {
            case 1: b.Add(0, Dt, w); break; // Partial step.
            case 2: b.Add(0, Dt, w); b.Add(0, Dt, w); break;
            case 3: b.Add(4, Dt, w); break;
            case 4: b.Add(0, Dt * 2, w); break;
            case 5: w.radius = 0; b.Add(0, Dt, w); break;
            case 6: w.fx = nan; b.Add(0, Dt, w); break;
            case 7: w.load = inf; b.Add(0, Dt, w); break;
            case 8: w.x = nan; b.Add(0, Dt, w); break;
            case 9: REQUIRE(!b.Begin(&ego, Dt, Dt)); break;
            case 10: b.Invalidate(); break;
            case 11: break; // Whole step absent after acquisition began.
            }
            if (fault != 1 && fault != 11) REQUIRE(b.State() == Stage::Invalid);
            b.End();
        }
        unsigned count = 0;
        REQUIRE(b.State() == Stage::Invalid && !b.Read(count) && !b.Arm(&ego, 2));
    }
}

void writeFixture(const char* filename, unsigned count, bool incomplete) {
    // Avoid the default Windows thread stack limit at full capacity.
    static AwHil::Recorder<unsigned> buffers[2];
    auto& b = buffers[incomplete ? 1 : 0];
    REQUIRE(!b.Arm(&ego, AwHil::MaxSteps + 1) && b.Arm(&ego, count));
    for (unsigned i = 0; i < count; ++i) {
        REQUIRE(b.Begin(&ego, static_cast<float>(123. + i * .01), Dt));
        for (unsigned j = 0; j < 4; ++j) {
            auto w = sample();
            w.x = i;
            w.y = j;
            if (j == 1) w.omega = 4;
            if (j == 2) { w.speed = -100; w.omega = -3; }
            if (j == 3) w.omega = 0;
            if (incomplete) {
                if (j == 0) w.contact = false; // Stale trace must not be published.
                if (j == 1) w.hit = false;
                if (j == 2) w.speed = -99.99;
                if (j == 3) w.load = 0;
            }
            b.Add(j, Dt, w);
        }
        b.End();
    }
    unsigned resolved = 0;
    const auto resolve = [&](unsigned material) {
        REQUIRE(material == 1);
        ++resolved;
        return R"(/Game/Test/"Road"\Surface)";
    };
    std::string json;
    REQUIRE(AwHil::Encode(b, Id, UINT64_MAX, UINT32_MAX, resolve, json));
    REQUIRE(resolved == count * (incomplete ? 2u : 4u));
    std::ofstream file(filename, std::ios::binary);
    file << json;
    file.close();
    REQUIRE(file.good());
}
} // namespace

int main() {
    controls();
    faults();
    writeFixture("full.json", AwHil::MaxSteps, false);
    writeFixture("missing.json", 2, true);
}
