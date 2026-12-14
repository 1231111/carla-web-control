// Encode a sealed snapshot. The background encoder never resolves a UObject.
#pragma once
#include "AwHilWheelCore.h"
#include <charconv>
#include <string>

namespace AwHil {
inline bool Number(std::string& out, double value) {
    char buf[64];
    const auto r = std::to_chars(buf, buf + sizeof(buf), value, std::chars_format::general, 17);
    if (r.ec != std::errc{} || !std::isfinite(value)) return false;
    out.append(buf, r.ptr);
    return true;
}

inline bool Identifier(const std::string& id) {
    return id.size() == 32 && id.find_first_not_of("0123456789abcdef") == std::string::npos;
}

template<class Material, class Resolve>
bool EncodeSteps(const Step<Material>* steps, unsigned n, const std::string& id, std::uint64_t world,
                 std::uint32_t actor, Resolve resolve, std::string& out) {
    if (!steps || n < 2 || n > MaxSteps || !actor || !Identifier(id)) return false;
    out = "{\"schemaVersion\":\"aw-hil.chaos-wheel-substeps/1\",\"captureId\":\"" + id +
          "\",\"worldId\":\"" + std::to_string(world) + "\",\"actorId\":" + std::to_string(actor) +
          ",\"stepCount\":" + std::to_string(n) + ",\"steps\":[";
    for (unsigned i = 0; i < n; ++i) {
        if (i) out += ',';
        const auto& s = steps[i];
        out += "{\"sequence\":" + std::to_string(i) + ",\"startS\":";
        if (!Number(out, s.start)) return false;
        out += ",\"dtS\":";
        if (!Number(out, s.dt)) return false;
        out += ",\"wheels\":[";
        for (unsigned j = 0; j < 4; ++j) {
            const auto& w = s.wheels[j];
            if (j) out += ',';
            out += "{\"index\":" + std::to_string(j);
            out += w.contact ? ",\"contact\":true" : ",\"contact\":false";
            out += ",\"materialPath\":";
            const std::string name = w.contact && w.hit ? resolve(w.material, i, j) : std::string{};
            if (name.size() > 1024) return false;
            if (name.empty()) out += "null";
            else {
                out += '"';
                for (const unsigned char c : name) {
                    if (c < 32) return false;
                    if (c == '"' || c == '\\') out += '\\';
                    out += static_cast<char>(c);
                }
                out += '"';
            }
            out += ",\"pointCm\":";
            if (w.contact && w.hit) {
                out += '[';
                if (!Number(out, w.x)) return false;
                out += ',';
                if (!Number(out, w.y)) return false;
                out += ',';
                if (!Number(out, w.z)) return false;
                out += ']';
            } else out += "null";
            const auto field = [&](const char* key, double value) {
                out += key;
                return Number(out, value);
            };
            if (!field(",\"fxRaw\":", w.fx) || !field(",\"loadRaw\":", w.load) ||
                !field(",\"surfaceFriction\":", w.friction) || !field(",\"omegaRadS\":", w.omega) ||
                !field(",\"radiusCm\":", w.radius) || !field(",\"groundSpeedCmS\":", w.speed))
                return false;
            out += ",\"slipRatio\":";
            double slip = 0;
            if (!w.Slip(slip)) out += "null";
            else if (!Number(out, slip)) return false;
            out += '}';
        }
        out += "]}";
        if (out.size() > 32 * 1024 * 1024 - 2) return false;
    }
    out += "]}";
    return true;
}

template<class Material, unsigned Capacity, class Resolve>
bool Encode(const Recorder<Material, Capacity>& buffer, const std::string& id, std::uint64_t world,
            std::uint32_t actor, Resolve resolve, std::string& out) {
    unsigned n = 0;
    const auto* steps = buffer.Read(n);
    return EncodeSteps(steps, n, id, world, actor,
        [&](const Material& material, unsigned, unsigned) { return resolve(material); }, out);
}
} // namespace AwHil
