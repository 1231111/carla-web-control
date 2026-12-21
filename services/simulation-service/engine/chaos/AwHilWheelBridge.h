// Public boundary of the opt-in ChaosVehicles build. No CARLA dependency here.
#pragma once
#include "CoreMinimal.h"
#include "PhysicalMaterials/PhysicalMaterial.h"
#include "AwHilWheelCore.h"

namespace AwHil {
using MaterialRef = TWeakObjectPtr<UPhysicalMaterial>;
using Capture = Recorder<MaterialRef>;

CHAOSVEHICLES_API Capture& Buffer();

// One scope per FChaosVehicleAsyncInput::Simulate. The worker may change between steps.
class PhysicsScope {
    PhysicsScope* previous;
    bool recording;
    static thread_local PhysicsScope* current;
public:
    PhysicsScope(const void* target, double start, double dt);
    ~PhysicsScope();
    PhysicsScope(const PhysicsScope&) = delete;
    PhysicsScope& operator=(const PhysicsScope&) = delete;

    // The solver owns all wheel and hit data. Do not resolve the UObject here.
    template<class Sim, class Hits>
    static void AfterWheel(int32 index, double dt, Sim& tire, const Hits& traces) {
        if (!current || !current->recording) return;
        if (index < 0 || index >= 4 || traces.Num() != 4) {
            Buffer().Invalidate();
            return;
        }
        const auto& hit = traces[index];
        Wheel<MaterialRef> w;
        w.contact = tire.InContact();
        w.hit = w.contact && hit.bBlockingHit && !hit.bStartPenetrating;
        if (w.hit) {
            w.material = hit.PhysMaterial;
            w.x = hit.ImpactPoint.X;
            w.y = hit.ImpactPoint.Y;
            w.z = hit.ImpactPoint.Z;
        }
        w.fx = tire.GetForceFromFriction().X;
        w.load = tire.GetWheelLoadForce();
        w.friction = tire.GetSurfaceFriction();
        w.omega = tire.GetAngularVelocity();
        w.radius = tire.GetEffectiveRadius();
        w.speed = tire.GetRoadSpeed();
        Buffer().Add(static_cast<unsigned>(index), dt, w);
    }
};
} // namespace AwHil
