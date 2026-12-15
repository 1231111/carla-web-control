"""Rebuild coast.html with Python 3.12. Use --check for a read-only comparison."""
import argparse
import json
import math
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "services/platform-api")]
from scripts import public_coastdown as coast


STYLES = {
    "stock": ("CARLA 原生", "#b34319", "none"),
    "road1": ("补偿 1", "#004db0", "none"),
    "road2": ("补偿 2", "#7054be", "8 8"),
    "road3": ("补偿 3", "#12839e", "3 13"),
    "street": ("TUM 道路", "#00654f", "12 6"),
    "dyno": ("TUM 测功机", "#7d5482", "none"),
}


def draw(speed, traces):
    """Plot all samples inside each time window. Only boundary points are interpolated."""
    end_speed = speed * 4 // 5
    limit = math.ceil(max(span["seconds"] for _, span in traces.values()) / 2) * 2

    def x(t):
        return 52 + 840 * t / limit

    def y(v):
        return 47 + 232 * (speed - v) / (speed - end_speed)

    graph = [f'<svg viewBox="0 0 920 340" role="img" aria-label="{speed} 至 {end_speed} km/h 滑行曲线">'
             '<text x="12" y="19">车速 (km/h)</text><text x="892" y="333" text-anchor="end">相对时间 (s)</text>']
    for sec in range(0, limit + 1, 2):
        px = x(sec)
        graph.append(f'<path d="M{px} 31 V285"/><text x="{px}" y="307" text-anchor="middle">{sec}</text>')
    for v in range(end_speed, speed + 1, speed // 20):
        py = y(v)
        graph.append(f'<path d="M52 {py} H892"/><text x="40" y="{py+5}" text-anchor="end">{v}</text>')
    for key in ("dyno", "stock", "street", "road1", "road2", "road3"):
        points, span = traces[key]
        start = span["start"]["firstS"]
        stop = span["end"]["firstS"]
        selected = [(0, speed)] + [(t - start, v) for t, v in points if start < t < stop]
        selected.append((stop - start, end_speed))
        coords = " ".join(f"{x(t):.5f},{y(v):.5f}" for t, v in selected)
        label, color, dash = STYLES[key]
        width = {"dyno": 1.25, "street": 4, "road1": 3}.get(key, 2.5)
        graph.append(f'<g class="{key}" stroke="{color}"><title>{label} · {stop - start:.6f} s</title>'
                     f'<polyline fill="none" stroke-width="{width}" stroke-dasharray="{dash}" points="{coords}"/>'
                     f'<circle cx="{x(stop - start):.5f}" cy="{y(end_speed)}" r="3" fill="white" stroke-width="2"/></g>')
    return "\n".join(graph + ["</svg>"])


def section(entry, public, runs):
    speed = entry["speedKph"]
    traces = {name: (points, entry["public"][name]) for name, points in public.items()}
    for obs in entry["observations"]:
        mode = obs["mode"]
        repeat = obs["repeat"]
        row = runs[speed, mode, repeat]  # Actor IDs may recur between worlds.
        points = coast.series(row)
        coast.check(coast.window(points, speed) == obs["window"], "trace mismatch")
        traces["stock" if mode == "stock" else f"road{repeat}"] = points, obs["window"]
    coast.check(traces.keys() == STYLES.keys(), "unexpected curves")
    table = []
    switches = []
    for key, (label, color, _) in STYLES.items():
        switches.append(f'<label style="color:{color}"><input type="checkbox" checked class="toggle-{key}">{label}</label>')
        _, span = traces[key]
        elapsed = span["seconds"]
        deltas = []
        for ref in ("street", "dyno"):
            value = coast.error_pct(span, traces[ref][1])
            deltas.append("—" if key in public else f"{value:+.3f}%")
        table.append(f'<tr><th scope="row" style="color:{color}">{label}</th><td>{elapsed:.6f}</td>'
                     f'<td>{deltas[0]}</td><td>{deltas[1]}</td></tr>')
    dyno = traces["dyno"][1]
    return f"""
<section id="s{speed}">
<h2>{speed} → {speed * 4 // 5} <small>km/h</small></h2>
<div class="switches" role="group" aria-label="显示曲线">{''.join(switches)}</div>
{draw(speed, traces)}
<div class="table"><table><thead><tr><th>数据来源</th><th>耗时 (s)</th><th>相对道路</th><th>相对测功机</th></tr></thead>
<tbody>{''.join(table)}</tbody></table></div>
<p>测功机记录向下穿过起始速度 {dyno['start']['downwardCrossings']} 次，穿过终止速度 {dyno['end']['downwardCrossings']} 次。计时均取首次。</p>
</section>"""


HEADER = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>Model 3 空挡滑行对照 · 2026-12-15</title>
<style>
*{box-sizing:border-box}
body{max-width:1000px;margin:auto;padding:3vw;color:#162943;background:#f6f8fb;font:16px/1.6 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
h1,h2{margin:6px 0;letter-spacing:-.02em}h1{font-size:clamp(26px,4vw,40px)}h2{font-size:26px}
p{margin:10px 0;color:#465871}small,footer,section p{font-size:14px;color:#4d6079}
header strong{color:#923b10}a{color:#174f9b;text-underline-offset:3px}
section{margin:24px 0;background:white;border:1px solid #dce4ee;padding:2.5%;border-radius:12px}
.switches{display:flex;gap:6px 18px;flex-wrap:wrap;font-size:14px}
label{cursor:pointer}input{margin-right:5px;accent-color:currentColor;vertical-align:middle}
svg{display:block;width:100%;margin-top:15px}svg text{font-size:15px;fill:#475a71}svg path{stroke:#dce3ed}
.table{overflow:auto}table{font-size:15px;border-collapse:collapse;width:100%;white-space:nowrap}
td,th{text-align:right;padding:6px 12px;border-bottom:1px solid #e5eaf0}th:first-child{text-align:left}
thead{background:#f2f6fa;color:#475a71}
@media(max-width:550px){th,td{padding:5px;font-size:12px}svg text{font-size:20px}}
@media print{body{padding:0;background:white;font-size:13px}section{break-inside:avoid}input{display:none}}
@media screen{
""" + "\n".join(f"section:has(.toggle-{key}:not(:checked)) svg .{key}{{display:none}}" for key in STYLES) + """
}
</style></head><body>
<header><small>车辆动力学　/　Tesla Model 3　/　2026-12-15</small>
<h1>空挡滑行对照</h1>
<strong>相对道路记录的最大绝对耗时偏差 · 原生 STOCK_ERROR%　补偿后 ROAD_ERROR%</strong>
<p>用 TUM 道路曲线拟合滑行阻力，再在 CARLA 1.0 中重复运行三次。测功机数据只作对照。
道路结果用于检查拟合效果，尚缺独立实车验证。各段均为空挡滑行，不评价再生制动、液压制动或轮端力。</p>
<p>横轴从车速首次向下穿过起始值算起，到首次降至起始值的 80% 为止。只对边界作线性插值，区间内逐点连线，保留原始波动。
三次补偿曲线接近重合，可取消勾选以单独查看。相对差值为仿真耗时除以参照耗时再减一，正值代表用时更长。</p>
<nav><a href="#s20">20 → 16</a>　<a href="#s40">40 → 32</a>　<a href="#s60">60 → 48 km/h</a></nav></header>"""


def render():
    probe, model, road = coast.archived()
    result = coast.compare(probe, model, road)
    coast.check(result == json.loads((HERE / "results.json").read_bytes()), "summary mismatch")
    public = {key: coast.parse_coast(coast.source(name)) for key, name in
              (("street", coast.STREET), ("dyno", coast.DYNO))}
    runs = {}
    for raw in (probe, road):
        for trial in json.loads(raw)["trials"]:
            case = trial["case"]
            runs[case["speedKph"], case["mode"], case["repeat"]] = trial
    blocks = [section(entry, public, runs) for entry in result["windows"]]
    header = HEADER
    for mode in ("stock", "road"):
        error = max(abs(obs["versusStreetPct"]) for entry in result["windows"]
                    for obs in entry["observations"] if obs["mode"] == mode)
        header = header.replace(mode.upper() + "_ERROR", f"{error:.2f}")
    return "\n".join([header, *blocks, """<footer>
<p>CARLA 采样间隔 50 ms，道路 100 ms，测功机 17–23 ms。耗时显示六位小数用于复算，不能据此推断测量精度。</p>
公开数据由 Nico Rosenberger 等（TUM，2024）提供。
<a href="https://doi.org/10.14459/2024mp1735494">DOI 10.14459/2024mp1735494</a> ·
<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>。已截取速度区间、对齐时间并绘图。
</footer></body></html>
"""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = HERE / "coast.html"
    markup = render()
    if args.check:
        coast.check(output.read_text(encoding="utf-8") == markup, "coast.html mismatch")
    else:
        output.write_text(markup, encoding="utf-8", newline="\n")
    print(output)
