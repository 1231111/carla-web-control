#include "AwHilWheelBridge.h"

namespace AwHil {
namespace {
Capture WheelRecorder;
}
Capture& Buffer() { return WheelRecorder; }

thread_local PhysicsScope* PhysicsScope::current = nullptr;
PhysicsScope::PhysicsScope(const void* target, double start, double dt)
    : previous(current), recording(Buffer().Begin(target, start, dt)) {
    current = this;
}
PhysicsScope::~PhysicsScope() {
    current = previous;
    if (recording) Buffer().End();
}
} // namespace AwHil
