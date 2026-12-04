/* Freestanding C example for aw-hil.brake-wasm/1. Input is valid aw-hil.braking/1.0 JSON.
 * At 1.5 m/s or above request a mild brake. Always honor mandatoryBrake.
 * This speed threshold exercises the interface; it is not a calibrated AEB algorithm.
 * Build with clang and wasm-ld, without a C runtime:
 * clang --target=wasm32 -Os -nostdlib -fno-builtin -Wl,--no-entry -Wl,--export-memory
 *   -Wl,--initial-memory=131072 -Wl,--max-memory=1048576 -Wl,-z,stack-size=8192
 *   -Wl,--strip-all example-brake.c -o example-brake.wasm
 */
typedef unsigned int u32;
typedef unsigned long long u64;
typedef struct { const char *start, *end; } Slice;
static char output[16384];
extern char __heap_base;

__attribute__((export_name("alloc")))
u32 allocate_input(u32 length) {
    u32 base = (u32)&__heap_base;
    if (length > 1048576u - base) return (u32)-1;
    u32 pages = (base + length + 65535u) / 65536u;
    u32 current = __builtin_wasm_memory_size(0);
    if (pages > current && __builtin_wasm_memory_grow(0, pages - current) == (u32)-1) return (u32)-1;
    return base;
}

static const char *whitespace(const char *p, const char *end) {
    while (p < end && (unsigned char)*p <= 32) ++p;
    return p;
}

static const char *after_string(const char *p, const char *end) {
    ++p;
    while (p < end) {
        char c = *p++;
        if (c == '"') break;
        if (c == '\\' && p < end) ++p;
    }
    return p;
}

static const char *after_value(const char *p, const char *end) {
    if (*p == '"') return after_string(p, end);
    if (*p == '[' || *p == '{') {
        int depth = 0;
        while (p < end) {
            if (*p == '"') { p = after_string(p, end); continue; }
            char c = *p++;
            if (c == '[' || c == '{') ++depth;
            if ((c == ']' || c == '}') && --depth == 0) break;
        }
        return p;
    }
    while (p < end && *p != ',' && *p != '}' && *p != ']' && (unsigned char)*p > 32) ++p;
    return p;
}

static int equals(Slice s, const char *text) {
    while (s.start < s.end && *text && *s.start == *text) { ++s.start; ++text; }
    return s.start == s.end && !*text;
}

static Slice field(Slice object, const char *name) {
    const char *p = whitespace(object.start, object.end);
    if (p < object.end && *p++ == '{') {
        while ((p = whitespace(p, object.end)) < object.end && *p == '"') {
            const char *key_end = after_string(p, object.end);
            Slice key = {p + 1, key_end - 1};
            p = whitespace(key_end, object.end);
            if (p == object.end || *p++ != ':') break;
            p = whitespace(p, object.end);
            if (p == object.end) break;
            Slice value = {p, after_value(p, object.end)};
            if (equals(key, name)) return value;
            p = whitespace(value.end, object.end);
            if (p == object.end || *p++ != ',') break;
        }
    }
    return (Slice){object.end, object.end};
}

/* Parse the finite, nonnegative speed in JSON decimal or exponent notation. */
static double speed_value(Slice s) {
    double n = 0., place = .1;
    const char *p = s.start;
    while (p < s.end && *p >= '0' && *p <= '9') n = n * 10 + (*p++ - '0');
    if (p < s.end && *p == '.') {
        ++p;
        while (p < s.end && *p >= '0' && *p <= '9') { n += (*p++ - '0') * place; place *= .1; }
    }
    if (p < s.end && (*p == 'e' || *p == 'E')) {
        ++p;
        int minus = p < s.end && *p == '-';
        if (p < s.end && (*p == '-' || *p == '+')) ++p;
        int exponent = 0;
        while (p < s.end && exponent < 320) exponent = exponent * 10 + (*p++ - '0');
        while (exponent-- > 0) n *= minus ? .1 : 10.;
    }
    return n;
}

static int append(char **cursor, const char *text) {
    while (*text && *cursor < output + sizeof output) *(*cursor)++ = *text++;
    return *text == 0;
}

__attribute__((export_name("brake")))
u64 brake(u32 address, u32 length) {
    Slice input = {(const char *)address, (const char *)address + length};
    const char *keys[] = {"schemaVersion", "requestId", "algorithmVersionId", "source", "frame", "simulationTime"};
    char *out = output;
    append(&out, "{");
    for (u32 i = 0; i < 6; ++i) {
        Slice value = field(input, keys[i]);
        if (value.start == value.end || !append(&out, i ? ",\"" : "\"") ||
            !append(&out, keys[i]) || !append(&out, "\":") ||
            (u32)(value.end - value.start) > (u32)(output + sizeof output - out)) return 0;
        while (value.start != value.end) *out++ = *value.start++;
    }
    int required = equals(field(input, "mandatoryBrake"), "true");
    double speed = speed_value(field(field(input, "vehicle"), "speedMps"));
    const char *decision = required ? ",\"brake\":1,\"reason\":\"mandatory-brake\"}" :
        speed >= 1.5 ? ",\"brake\":0.35,\"reason\":\"speed-at-or-above-1.5-mps\"}" :
                       ",\"brake\":0,\"reason\":\"below-example-speed-threshold\"}";
    if (!append(&out, decision)) return 0;
    return ((u64)(u32)output << 32) | (u32)(out - output);
}
