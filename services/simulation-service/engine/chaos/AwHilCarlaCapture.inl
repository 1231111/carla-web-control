// Included only by CarlaWheeledVehicle.cpp in a dedicated test build.
#include "AwHilWheelBridge.h"
#include "AwHilWheelJson.h"
#include "Carla/Game/CarlaEpisode.h"
#include "Async/Async.h"
#include "HAL/FileManager.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include <vector>

namespace AwHil {
class VehicleCapture {
    uint32 actorId = 0;
    uint32 count = 0;
    uint64 worldId = 0;
    FString captureId;
    FString path;
    const ACarlaWheeledVehicle* owner = nullptr;
    const void* movement = nullptr;
    bool enabled = false;

    static bool PositiveId(const TCHAR* key, uint32& value) {
        FString input;
        if (!FParse::Value(FCommandLine::Get(), key, input) || input.Len() > 10) return false;
        const uint64 parsed = FCString::Strtoui64(*input, nullptr, 10);
        if (!parsed || parsed > MAX_uint32 || input != FString::Printf(TEXT("%llu"), parsed)) return false;
        value = static_cast<uint32>(parsed);
        return true;
    }

    void Stop(const TCHAR* reason) {
        enabled = false;
        Buffer().Invalidate();
        UE_LOG(LogTemp, Error, TEXT("AwHil wheel capture aborted: %s"), reason);
    }

    void Publish() {
        enabled = false;
        // Only immutable, fully committed steps reach this point. Resolve weak
        // material references on the game thread, never on a solver worker.
        unsigned size = 0;
        const auto* source = Buffer().Read(size);
        if (!source || size != count) {
            Stop(TEXT("incomplete buffer"));
            return;
        }
        std::vector<Step<MaterialRef>> snapshot(source, source + size);
        std::vector<std::string> paths(1);
        TMap<const UPhysicalMaterial*, unsigned> resolved;
        std::vector<unsigned> lookup;
        lookup.reserve(size * 4);
        for (const auto& step : snapshot) {
            for (const auto& wheel : step.wheels) {
                lookup.push_back(0);
                if (!wheel.contact || !wheel.hit) continue;
                const auto* object = wheel.material.Get();
                if (!object) continue;
                unsigned& slot = resolved.FindOrAdd(object);
                if (!slot) {
                    slot = static_cast<unsigned>(paths.size());
                    paths.emplace_back(TCHAR_TO_UTF8(*object->GetPathName()));
                }
                lookup.back() = slot;
            }
        }
        // Use UE-managed work, not an untracked thread. Never replace an earlier capture.
        Async(EAsyncExecution::ThreadPool, [dest = path, id = captureId, world = worldId, actor = actorId,
              data = MoveTemp(snapshot), names = MoveTemp(paths), indices = MoveTemp(lookup)]() {
            std::string payload;
            const bool ok = EncodeSteps(data.data(), static_cast<unsigned>(data.size()), TCHAR_TO_UTF8(*id),
                world, actor, [&](const MaterialRef&, unsigned i, unsigned j) {
                    return names[indices[i * 4 + j]];
                }, payload);
            if (!ok) {
                UE_LOG(LogTemp, Error, TEXT("AwHil wheel capture encoding failed: %s"), *dest);
                return;
            }
            auto& files = IFileManager::Get();
            const FString temp = dest + TEXT(".pending");
            const TArrayView<const uint8> bytes(
                reinterpret_cast<const uint8*>(payload.data()), static_cast<int32>(payload.size()));
            if (!files.MakeDirectory(*FPaths::GetPath(dest), true) ||
                !FFileHelper::SaveArrayToFile(bytes, *temp, &files, FILEWRITE_NoReplaceExisting) ||
                files.FileSize(*temp) != static_cast<int64>(payload.size()) ||
                !files.Move(*dest, *temp, false, false, false, true)) {
                UE_LOG(LogTemp, Error, TEXT("AwHil wheel capture not published: %s"), *dest);
            }
        });
    }
public:
    VehicleCapture() {
        if (!FParse::Value(FCommandLine::Get(), TEXT("-AwHilWheelCapture="), captureId)) return;
        if (!Identifier(TCHAR_TO_UTF8(*captureId)) ||
            !PositiveId(TEXT("-AwHilWheelActor="), actorId) ||
            !PositiveId(TEXT("-AwHilWheelSteps="), count) || count < 2 || count > MaxSteps) {
            Stop(TEXT("invalid capture arguments"));
            return;
        }
        path = FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("AwHilWheels"), captureId + TEXT(".json"));
        if (FPaths::FileExists(path) || FPaths::FileExists(path + TEXT(".pending"))) {
            Stop(TEXT("capture ID already exists"));
            return;
        }
        enabled = true;
    }

    void Tick(ACarlaWheeledVehicle* vehicle, const void* component) {
        if (!enabled || (owner && owner != vehicle)) return;
        const auto* episode = UCarlaStatics::GetCurrentEpisode(vehicle);
        const auto* record = episode && episode->bIsPrimaryServer ? episode->FindCarlaActor(vehicle) : nullptr;
        if (!owner) {
            if (!record || record->GetActorId() != actorId) return;
            if (!Buffer().Arm(component, count)) {
                Stop(TEXT("cannot arm"));
                return;
            }
            worldId = episode->GetId();
            owner = vehicle;
            movement = component;
        }
        if (!record || record->GetActorId() != actorId || movement != component ||
            episode->GetId() != worldId || Buffer().State() == Stage::Invalid) {
            Stop(TEXT("source, clock or wheel set invalid"));
            return;
        }
        if (Buffer().State() == Stage::Full) Publish();
    }

    void End(ACarlaWheeledVehicle* vehicle) {
        if (enabled && owner == vehicle) Stop(TEXT("vehicle ended before publication"));
    }
};

static VehicleCapture& GameCapture() {
    static VehicleCapture instance;
    return instance;
}
} // namespace AwHil
