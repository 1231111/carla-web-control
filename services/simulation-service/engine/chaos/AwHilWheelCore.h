// Bounded, single-use recorder. No engine headers, I/O or allocations on the producer.
#pragma once

#include <atomic>
#include <cmath>
#include <cstdint>

namespace AwHil {
constexpr unsigned MaxSteps = 4096;
enum class Stage : unsigned { Idle, Armed, Writing, Full, Invalid };
static_assert(std::atomic<Stage>::is_always_lock_free);

template<class Material>
struct Wheel {
    Material material{};
    double x{}, y{}, z{};
    double fx{}, load{}, friction{}, omega{}, radius{}, speed{};
    bool contact{}, hit{};

    bool Valid() const {
        return std::isfinite(fx) && std::isfinite(load) &&
               std::isfinite(friction) && friction >= 0 &&
               std::isfinite(omega) && std::isfinite(radius) && radius > 0 &&
               std::isfinite(speed) && (!hit || (std::isfinite(x) && std::isfinite(y) && std::isfinite(z)));
    }
    bool Slip(double& result) const {
        if (!contact || std::abs(speed) < 100.0) return false;
        result = (omega * radius - speed) / std::abs(speed);
        return std::isfinite(result);
    }
};

template<class Material>
struct Step {
    double start{}, dt{};
    Wheel<Material> wheels[4]{};
};

template<class Material, unsigned Capacity = MaxSteps>
class Recorder {
    static_assert(Capacity >= 2 && Capacity <= MaxSteps);
    std::atomic<Stage> state{Stage::Idle};
    const void* owner = nullptr;
    unsigned wanted = 0, used = 0, mask = 0;
    Step<Material> data[Capacity]{};

public:
    Stage State() const { return state.load(std::memory_order_acquire); }
    // Game thread only. No reset or reuse, including after vehicle destruction.
    bool Arm(const void* target, unsigned count) {
        if (!target || count < 2 || count > Capacity || State() != Stage::Idle) return false;
        owner = target;
        wanted = count;
        state.store(Stage::Armed, std::memory_order_release);
        return true;
    }
    void Invalidate() { state.store(Stage::Invalid, std::memory_order_release); }
    // One simulation invocation for the selected movement component.
    bool Begin(const void* target, double start, double dt) {
        Stage expected = State();
        if ((expected != Stage::Armed && expected != Stage::Writing) || target != owner) return false;
        if (expected == Stage::Writing ||
            !state.compare_exchange_strong(expected, Stage::Writing, std::memory_order_acq_rel)) {
            Invalidate();
            return false;
        }
        if (used >= wanted || !std::isfinite(start) || start < 0 || !std::isfinite(dt) ||
            dt <= 0 || (used && start <= data[used - 1].start)) {
            Invalidate();
            return false;
        }
        data[used].start = start;
        data[used].dt = dt;
        mask = 0;
        return true;
    }
    void Add(unsigned index, double dt, const Wheel<Material>& sample) {
        if (State() != Stage::Writing) return;
        if (index >= 4 || (mask & (1u << index)) || !sample.Valid() || dt != data[used].dt) {
            Invalidate();
            return;
        }
        data[used].wheels[index] = sample;
        mask |= 1u << index;
    }
    void End() {
        if (State() != Stage::Writing) return;
        // Sleeping vehicles may have no simulation before the first sample.
        if (mask == 15) ++used;
        else if (mask || used) {
            Invalidate();
            return;
        }
        Stage writing = Stage::Writing;
        state.compare_exchange_strong(writing, used == wanted ? Stage::Full : Stage::Armed,
                                      std::memory_order_release);
    }
    const Step<Material>* Read(unsigned& count) const {
        if (State() != Stage::Full) return nullptr;
        count = wanted;
        return data;
    }
};
} // namespace AwHil
