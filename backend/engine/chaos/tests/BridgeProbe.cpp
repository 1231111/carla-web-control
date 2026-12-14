// Offline ABI-independent stand-ins exercise the real collector and its worker scope.
// No vendored Unreal headers, no simulated output used for acceptance.
#include "../AwHilWheelBridge.h"
#include <cassert>
#include <thread>

namespace {
struct Vector { double X, Y, Z; };
struct Hit {
    bool bBlockingHit = true;
    bool bStartPenetrating = false;
    Vector ImpactPoint{100., 200., 300.};
    unsigned PhysMaterial = 1;
};
struct Traces {
    int Num() const { return 4; }
    Hit operator[](int i) const {
        Hit hit;
        hit.PhysMaterial = static_cast<unsigned>(i + 1);
        hit.bStartPenetrating = i == 2;
        return hit;
    }
};
struct Tire {
    int index;
    bool InContact() const { return index != 3; }
    Vector GetForceFromFriction() const { return {-123.5, 5., 9.}; }
    double GetWheelLoadForce() const { return 780.; }
    double GetSurfaceFriction() const { return .5; }
    double GetAngularVelocity() const { return 5.; }
    double GetEffectiveRadius() const { return 30.; }
    double GetRoadSpeed() const { return 125.; }
};
int target, bystander;
void collect(const void* vehicle, double start) {
    AwHil::PhysicsScope scope(vehicle, start, .01);
    for (int i = 0; i < 4; ++i) {
        Tire wheel{i};
        AwHil::PhysicsScope::AfterWheel(i, .01, wheel, Traces{});
        if (i == 1 && vehicle == &target) collect(&bystander, start);
    }
}
}

int main() {
    collect(&target, 0);
    assert(AwHil::Buffer().Arm(&target, 2));
    std::thread first(collect, &target, 0.);
    std::thread other(collect, &bystander, 100.);
    first.join();
    other.join();
    collect(&target, .01);
    unsigned n = 0;
    const auto* steps = AwHil::Buffer().Read(n);
    assert(steps && n == 2 && steps[1].start == .01);
    for (unsigned i = 0; i < n; ++i) {
        const auto* wheels = steps[i].wheels;
        assert(wheels[0].fx == -123.5 && wheels[0].load == 780.);
        assert(wheels[0].friction == .5 && wheels[0].z == 300.);
        assert(wheels[1].material == 2 && wheels[1].hit);
        assert(wheels[2].contact && !wheels[2].hit && !wheels[2].material);
        assert(!wheels[3].contact && !wheels[3].hit && !wheels[3].material);
        double slip{};
        assert(wheels[0].Slip(slip) && slip == .2);
    }
}
