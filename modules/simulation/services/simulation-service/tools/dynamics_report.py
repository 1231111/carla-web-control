"""Self-contained dynamics report. No network requests, smoothing or re-scoring."""
from __future__ import annotations

import base64
from hashlib import sha256
from html import escape
from io import StringIO
import json
import math


_STATUS = {"blocked": "阻塞", "fail": "未通过", "pass": "通过"}
_SOURCE = {"preflight": "预检", "carla-native": "CARLA 原生仿真",
           "external-simulation": "外部仿真 · 离线复算",
           "offline": "离线诊断", "test-fixture": "合成测试数据"}
_MANEUVERS = {"acceleration": "加速", "coast": "滑行", "brake": "常规制动",
              "emergency": "紧急制动", "step": "阶跃转向", "slalom": "蛇形转向", "steady": "稳态转向"}
_SHARED = ("tS", "speedMps", "accelMps2", "distanceM", "yawRateDegS", "sideslipDeg",
           "roadWheelDeg", "brakePressureKPa", "lateralAccelMps2")
_NATIVE = _SHARED + ("originSlipDeg", "requestedBrake", "appliedBrake", "requestedSteer",
                     "appliedSteer", "modelPressureKPa", "requestedThrottle", "appliedThrottle", "frame",
                     "confirmedThrottle", "confirmedBrake", "confirmedSteer")


def _case_title(case, historical, blueprint):
    # The archive's case ID contains both the exact blueprint and the tire multiplier.
    parts = [case.get("id") if historical else blueprint, _MANEUVERS.get(case.get("maneuver"), "工况")]
    if case.get("speedKph") is not None:
        prefix = "初速 " if historical else ""
        parts.append(f"{prefix}{case['speedKph']:.4g} km/h")
    if case.get("direction") in (-1, 1):
        parts.append("向左" if case["direction"] < 0 else "向右")
    if case.get("targetG", 0):
        parts.append(f"目标 {case['targetG']} g")
    if case.get("repeat") is not None:
        parts.append(f"第 {case['repeat']} 次")
    parts.append({"calibration": "标定", "holdout": "独立留出"}.get(case.get("split")))
    return " · ".join(str(part) for part in parts if part)


def _pack(samples, fields, interval):
    """Store numeric columns once. Retain every timestamp and null gap."""
    rows = samples or []
    columns = {}
    for key in fields:
        values = [row.get(key) for row in rows]
        if key != "tS" and all(value is None for value in values):
            continue
        if any(value is not None and (type(value) not in (int, float) or not math.isfinite(value))
               for value in values):
            raise ValueError(f"non-numeric {key} in dynamics report")
        columns[key] = values
    # Gaps are breaks in every signal. Do not treat separated valid numbers as adjacent.
    times = columns["tS"]
    columns["breaks"] = [i for i in range(1, len(times)) if times[i] is not None
                         and times[i - 1] is not None and times[i] - times[i - 1] > interval]
    return columns


def _json(value):
    # Script raw text forbids literal end tags, including in inert JSON blocks.
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return raw.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def _hash(text):
    return base64.b64encode(sha256(text.encode("utf-8")).digest()).decode("ascii")


def render_report(report: dict) -> str:
    """Render a run in the runner's case order, loading one trace pair at a time."""
    cases = report.get("cases", [])
    source = _SOURCE.get(report.get("source"), "来源待核实")
    status = _STATUS.get(report.get("status"), "待核实")
    historical = report.get("source") == "offline"
    plan = report.get("plan") or {}
    index = []
    for entry in cases:
        evaluation = entry.get("evaluation") or {}
        case = entry["case"]
        index.append({"case": case, "status": evaluation.get("status", "blocked"),
                      "title": _case_title(case, historical, plan.get("blueprintId"))})
    context = []
    if plan:
        context.append(f"计划 {len(plan.get('cases', []))} 项，未执行 {len(report.get('unattempted', []))} 项")
        if plan.get("loadCase"):
            context.append("载荷 " + str(plan["loadCase"]))
        if plan.get("surface") in ("dry", "wet"):
            context.append("目标干路" if plan["surface"] == "dry" else "目标湿路")
    preflight = report.get("preflight")
    if preflight:
        for name, key, threshold in (("可用物理内存", "physicalBytes", "minPhysicalGiB"),
                                     ("可用提交额度", "commitAvailableBytes", "minCommitGiB")):
            context.append(f"{name} {preflight[key]/2**30:.2f} GiB，要求 ≥{preflight[threshold]} GiB")
    if historical:
        context.append("历史制动轨迹仅展示车速和车道纵向投影距离。轮胎倍率与路面附着系数分别核验。")
    reasons = "".join(f"<li>{escape(str(message))}</li>" for message in report.get("reasons", []))
    counts = "　".join(f"{label} {sum(row['status'] == key for row in index)}"
                      for key, label in _STATUS.items())
    csp = (f"default-src 'none'; style-src 'sha256-{_hash(_CSS)}'; script-src 'sha256-{_hash(_JS)}'; "
           "base-uri 'none'; form-action 'none'")
    page = StringIO()
    page.write(f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>车辆动力学试验报告</title><style>{_CSS}</style></head>
<body><main data-history="{int(historical)}"><header>
<div><strong>AW-HIL　/　{source}</strong><h1>车辆动力学试验报告</h1>
<code>{escape(str(report.get("runId") or "未分配运行编号"))}</code></div>
<div><b>本次检查　{status}</b><p>工况 {len(cases)}　{counts}</p>
<span class="blocked">仅供专项核对，未签署生产验收</span></div></header>
<p>{escape("　·　".join(context))}</p><ul class="blocked">{reasons}</ul>
<noscript>查看曲线及逐项判定需要启用浏览器本地脚本。</noscript>
<p id="empty">{"正在载入工况数据" if cases else "未记录工况，无法生成曲线或配对判定。"}</p>
{_PANEL}
<footer>判定使用未舍入的原始数据。缺测以破折号表示。逐帧数值与完整判定依据见同批原始文件。</footer>
<script type="application/json" id="cases">{_json(index)}</script>
<script type="application/json" id="maneuvers">{_json(_MANEUVERS)}</script>
""")
    for number, entry in enumerate(cases):
        # Long lists of threshold exceedances stay in the machine-readable report.
        evaluation = entry.get("evaluation") or {}
        metrics = {key: {k: v for k, v in m.items() if k not in ("aboveLimitAtS", "aboveLimitFrames")}
                   for key, m in evaluation.get("metrics", {}).items()}
        pair = {"simulation": _pack(entry.get("samples"), _NATIVE, .050001),
                "reference": _pack(entry.get("reference"), _SHARED, .010000001),
                "metrics": metrics, "events": [evaluation.get("simulation"), evaluation.get("reference")],
                "reasons": [*entry.get("reasons", []), *evaluation.get("reasons", [])]}
        page.write(f'<script type="application/json" id="pair{number}">{_json(pair)}</script>')
    page.write(f"<script>{_JS}</script></main></body></html>")
    return page.getvalue()


_PANEL = """
<section id="panel" hidden>
<nav>
<label>动作<select id="kind"><option value="">全部动作</option></select></label>
<label id="subset">样本<select id="split"><option value="">全部样本</option><option value="calibration">标定</option><option value="holdout">独立留出</option></select></label>
<label>结论<select id="state"><option value="">全部结论</option></select></label>
<label class="grow">当前工况<select id="chooser"></select></label>
<button id="prev">上一项</button><button id="next">下一项</button>
</nav>
<section id="detail">
<div class="line"><h2 id="caseName"></h2><b id="verdict"></b><code id="caseId"></code></div>
<ul id="caseReasons" class="blocked"></ul>
<div class="scroll"><table id="metrics"></table></div>
<div class="line" id="events"></div>
<section id="curves">
<div class="line"><h2>响应曲线</h2><span id="sizes"></span></div>
<p>横轴为相对触发时间（秒）。选中曲线或拖动滑块查看采样值。另一数据源仅显示同一时刻的原始点，不对缺测插值。</p>
<p id="gaps" class="blocked"></p>
<div class="line" id="cursor">
<label>取点<select id="clock"><option value="simulation">仿真</option><option value="reference">参考</option></select></label>
<button id="back">前一点</button>
<input class="grow" type="range" id="seek" min="0" step="1" aria-label="采样序号">
<button id="forward">后一点</button>
<output id="point" for="clock seek"></output>
</div>
<div class="plots" id="plots"></div>
<p id="modelNote">车体原点侧偏角为估计量，不能替代质心侧偏角。下发值为归一化指令，模型压力不参与实测建压判定。</p>
<details><summary>查看选中时刻的原始数值</summary><div class="scroll"><table id="raw"></table></div></details>
</section>
<p id="noData" class="blocked"></p>
</section>
</section>
"""

_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#0b1120;color:#f8fafc;font:14px/1.55 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1680px;margin:auto;padding:clamp(12px,2vw,36px)}
header,nav,.line{display:flex;flex-wrap:wrap;align-items:center;gap:12px}
header{justify-content:space-between;padding-bottom:16px;border-bottom:1px solid #334155}
strong{letter-spacing:.08em;color:#38bdf8}
h1,h2,p,ul{margin:6px 0}
h1{font-size:24px}h2{font-size:18px}
code,footer,p,#sizes{color:#afbed1}
code,li,h2,td{overflow-wrap:anywhere}
.blocked{color:#fbbf24}.fail{color:#fb7185}.pass{color:#4ade80}
ul{padding-left:20px;max-height:180px;overflow:auto}ul:empty{display:none}
nav{margin:18px 0;background:#111827;padding:12px;align-items:end}
button,select,input{font:inherit;cursor:pointer;color:inherit;accent-color:#38bdf8}
button,select{background:#1e293b;border:1px solid #475569;padding:6px 10px;border-radius:4px}
button:disabled{opacity:.45;cursor:default}button:hover:enabled{border-color:#38bdf8}
select{display:block;width:100%;margin-top:4px}
.grow{flex:1 1 220px;min-width:0}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;margin:8px 0 12px}
th,td{padding:7px 12px;white-space:nowrap;text-align:right;border-bottom:1px solid #29384e}
th{background:#1e293b;font-weight:500;color:#cbd5e1}
th:first-child,td:first-child{text-align:left}
td small{display:block;color:#afbed1}
#events{color:#cbd5e1;gap:6px 24px;margin:6px 0}
#metrics:empty,#events:empty,#noData:empty,#gaps:empty{display:none}
#curves{border-top:1px solid #334155;margin-top:14px;padding-top:10px}
#cursor{position:sticky;top:0;background:#0b1120;padding:8px 0;z-index:1}
#cursor label{display:flex;align-items:center;gap:8px;white-space:nowrap}
#clock{width:auto;margin:0}output{min-width:210px}
.plots{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,460px),1fr));gap:12px}
main[data-history="1"] .plots{grid-template-columns:repeat(auto-fit,minmax(min(100%,550px),1fr))}
article{background:#111827;border:1px solid #334155;padding:12px}
article .line{gap:4px 12px;font-size:13px}article b{margin-right:auto}
.sim{color:#38bdf8}.ref{color:#fbbf24}.model{color:#c4b5fd}
article svg{display:block;width:100%;cursor:crosshair}
article p{text-align:center;margin:18px 0}
svg text{fill:#afbed1;font:12px system-ui}
summary{cursor:pointer;color:#38bdf8;padding:10px 0}
footer{margin-top:18px;border-top:1px solid #334155;padding-top:14px}
@media print{body{print-color-adjust:exact}nav,button,input,#clock{display:none}#cursor{position:static}
article{break-inside:avoid}ul,.scroll{overflow:visible;max-height:none}table{font-size:11px}td,th{padding:4px}}
"""

_JS = r"""
'use strict';
const $ = id => document.getElementById(id);
const read = id => JSON.parse($(id).textContent);
const cases = read('cases');
const kinds = new Map(Object.entries(read('maneuvers')));
const historical = document.querySelector('main').dataset.history === '1';
const verdicts = new Map(Object.entries({pass:'通过',fail:'未通过',blocked:'阻塞'}));
const labels = new Map(Object.entries({
  speedRmseMps:'速度 RMSE', accelRmseMps2:'纵向加速度 RMSE', coastTimeErrorPct:'滑行耗时偏差',
  stoppingDistanceErrorM:'停车距离偏差', pressure10ErrorMs:'建压 10% 时差', pressure90ErrorMs:'建压 90% 时差',
  roadWheelRmseDeg:'路轮转角 RMSE', yawRateRmseDegS:'横摆角速度 RMSE', sideslipRmseDeg:'质心侧偏角 RMSE',
  yawGainErrorPct:'稳态横摆增益偏差'}));
const events = {initialSpeedKph:'初速 (km/h)', accelerationTimeS:'达到目标速度 (s)', coastTimeS:'滑行至 80% (s)',
  stopTimeS:'停车时刻 (s)', stoppingDistanceM:'停车距离 (m)', steadyPressureKPa:'稳态压力 (kPa)',
  pressure10Ms:'建压 10% (ms)',pressure90Ms:'建压 90% (ms)', yawGain:'稳态横摆增益 (1/s)'};
const series = [
  ['速度','m/s','speedMps'], ['纵向加速度','m/s²','accelMps2'], ['累计行驶距离','m','distanceM'],
  ['横摆角速度','°/s','yawRateDegS'], ['质心侧偏角','°','sideslipDeg'], ['车体原点侧偏角估计','°','originSlipDeg'],
  ['横向加速度','m/s²','lateralAccelMps2'], ['路轮转角','°','roadWheelDeg'],
  ['制动压力','kPa','brakePressureKPa'], ['制动指令','','requestedBrake','appliedBrake'],
  ['转向指令','','requestedSteer','appliedSteer'], ['油门指令','','requestedThrottle','appliedThrottle']];
const num = value => Number.isFinite(value) ? String(Number(value.toPrecision(7))) : '—';
function add(parent, name, text='', css='') {
  const node = document.createElement(name);
  node.textContent = text; node.className = css; parent.append(node);
  return node;
}
function row(table, cells, header=false) {
  const line = add(table,'tr');
  for (const cell of cells) add(line,header?'th':'td',cell);
  return line;
}
function badge(node, status) {
  node.className = verdicts.has(status) ? status : 'blocked';
  node.textContent = verdicts.get(status) ?? '待核实';
}
function metrics(pair) {
  const table = $('metrics'); table.replaceChildren();
  if (Object.keys(pair.metrics).length) {
    row(table,['指标','单位','误差','扩展不确定度','误差 + 不确定度','上限','判定'],true);
    for (const [name,m] of Object.entries(pair.metrics)) {
      const tr = row(table,[labels.get(name) ?? name, m.unit ?? '', num(m.value), num(m.uncertainty),
        num(m.guardedValue), num(m.limit),'']);
      badge(tr.lastChild, m.status);
      if (m.sampleCount) add(tr.firstChild,'small',
        m.sampleCount+' 点 · P95 '+num(m.p95Abs)+' · P99 '+num(m.p99Abs)+' · 最大 '+num(m.maxAbs)+' @ '+num(m.worstAtS)+' s');
    }
  }
  const info = $('events'); info.replaceChildren();
  for (const [key,label] of Object.entries(events)) {
    const [a,b] = pair.events.map(event => event?.[key]);
    if (Number.isFinite(a) || Number.isFinite(b)) add(info,'span',label+
        (historical ? '　旧档案 '+num(a) : '　仿真 '+num(a)+' / 参考 '+num(b)));
  }
}
function svg(parent, name, attrs, label='') {
  const node = document.createElementNS('http://www.w3.org/2000/svg',name);
  for (const [key,value] of Object.entries(attrs)) node.setAttribute(key,String(value));
  node.textContent = label;
  parent.append(node);
  return node;
}
const sourceNames = {simulation:historical?'历史仿真':'仿真',reference:'参考'};
const colors = {sim:'#38bdf8',ref:'#fbbf24',model:'#c4b5fd'};
const left = 73, right = 508, topY = 14, bottom = 128;
let pair, domain, markers, raw;
function nearest(times, t) {
  let lo = 0, hi = times.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (times[mid] < t) lo = mid + 1;
    else hi = mid;
  }
  return lo && (lo === times.length || t-times[lo-1] < times[lo]-t) ? lo-1 : lo;
}
const x = t => left+(right-left)*(t-domain[0])/(domain[1]-domain[0]);
function pathData(source,values,y) {
  // Keep endpoints and both extrema in each pixel bucket, in timestamp order.
  // Each uninterrupted run is separate, even within the same horizontal pixel.
  const {tS:times,breaks} = pair[source];
  let pen=false, path='', start=-1, lo, hi, pixel;
  function flush(end) {
    if (start<0) return;
    const first=Math.min(lo,hi), last=Math.max(lo,hi);
    let previous=-1;
    for (const i of [start,first,last,end]) {
      if (i===previous) continue;
      path+=(pen?'L':'M')+x(times[i]).toFixed(2)+' '+y(values[i]).toFixed(2);
      if (!pen && i===end && (!Number.isFinite(values[i+1]) || breaks.has(i+1))) path+='l.1 0';
      previous=i;
      pen=true;
    }
    start=-1;
  }
  for (let i=0; i<times.length; i++) {
    const valid=Number.isFinite(values[i]);
    if (!valid || breaks.has(i)) { flush(i-1); pen=false; }
    if (!valid) continue;
    const col=Math.floor(x(times[i])*2);
    if (col!==pixel) flush(i-1);
    if (start<0) { start=lo=hi=i; pixel=col; }
    if (values[i]<values[lo]) lo=i;
    if (values[i]>values[hi]) hi=i;
  }
  flush(times.length-1);
  return path;
}
function chart([title,unit,key,applied], braking) {
  const article = add($('plots'),'article');
  const heading = add(article,'div','','line');
  if (key === 'distanceM' && braking) title = historical ? '车道纵向投影距离' : '制动距离（自触发累计）';
  add(heading,'b',title+(unit?' · '+unit:''));
  const lines = [['simulation',key,'sim',applied ? '请求' : sourceNames.simulation]];
  if (applied) {
    lines.push(['simulation',applied,'ref','下发']);
    const confirmed = applied.replace('applied','confirmed');
    if (pair.simulation[confirmed]) lines.push(['simulation',confirmed,'model','下一帧回读']);
  }
  else if (!historical && key !== 'originSlipDeg') lines.push(['reference',key,'ref','参考']);
  if (key === 'brakePressureKPa') lines.push(['simulation','modelPressureKPa','model','建压模型']);
  let low = Infinity, high = -Infinity;
  for (const [source,field,css,label] of lines) {
    const values = pair[source][field];
    for (const value of values ?? []) if (Number.isFinite(value)) {
      low = Math.min(low,value); high = Math.max(high,value);
    }
    const legend = add(heading,'span','',css);
    raw.push({name:title+' · '+label,source,values,legend,label,unit});
  }
  if (!Number.isFinite(low)) { add(article,'p','缺测'); return; }
  const pad = (high-low)*.08 || Math.max(Math.abs(low)*.05,.01);
  high += pad; low -= pad;
  if (['speedMps','distanceM','brakePressureKPa'].includes(key) && low<0 && low+pad>=0) low=0;
  const y = value => bottom-(bottom-topY)*(value-low)/(high-low);
  const plot = svg(article,'svg',{viewBox:'0 0 540 156', role:'img', 'aria-label':title});
  for (let i=0; i<=4; i++) {
    const y0 = bottom-i*(bottom-topY)/4, x0 = left+i*(right-left)/4;
    svg(plot,'line',{x1:left,x2:right,y1:y0,y2:y0,stroke:'#334155'});
    const yt = low+(high-low)*i/4;
    const label = Math.abs(yt)<(high-low)*1e-5 ? '0' : String(Number(yt.toPrecision(4)));
    svg(plot,'text',{x:left-8,y:y0+4,'text-anchor':'end'},label);
    svg(plot,'text',{x:x0,y:148,'text-anchor':'middle'},num(domain[0]+(domain[1]-domain[0])*i/4));
  }
  for (const [source,field,css] of lines) {
    const values = pair[source][field];
    if (!values) continue;
    const d=pathData(source,values,y);
    svg(plot,'path',{d,fill:'none',stroke:colors[css],'stroke-width':2,'stroke-linecap':'round',
      'stroke-dasharray':css==='ref'?'5 4':'none'});
  }
  markers.push(svg(plot,'line',{y1:topY,y2:bottom,stroke:'#e2e8f0','stroke-opacity':.8}));
  plot.addEventListener('click',event => {
    const local = new DOMPoint(event.clientX,event.clientY).matrixTransform(plot.getScreenCTM().inverse());
    const t = domain[0]+(local.x-left)/(right-left)*(domain[1]-domain[0]);
    $('seek').value = nearest(pair[$('clock').value].tS,t);
    inspect();
  });
}
function inspect() {
  const source = $('clock').value, times = pair[source].tS, index = Number($('seek').value), t = times[index];
  const frame=pair[source].frame?.[index];
  $('point').textContent = (index+1)+' / '+times.length+'　'+num(t)+' s'+(frame!=null?' · 帧 '+frame:'');
  $('back').disabled = index===0; $('forward').disabled = index===times.length-1;
  for (const marker of markers) {
    marker.setAttribute('x1',x(t)); marker.setAttribute('x2',x(t));
  }
  const table = $('raw');
  if (!table.firstChild) row(table,['信号','数据源','相对时间 (s)','数值','单位'],true);
  const indices = {simulation:nearest(pair.simulation.tS,t),reference:nearest(pair.reference.tS,t)};
  for (const channel of raw) {
    const stamps = pair[channel.source].tS;
    const i = indices[channel.source], match = Math.abs(stamps[i]-t) < 1e-9;
    const value = match ? channel.values?.[i] : null;
    channel.legend.textContent = channel.label+' '+num(value);
    channel.cells ??= row(table,[channel.name,sourceNames[channel.source],'','',channel.unit]).cells;
    channel.cells[2].textContent=match ? stamps[i] : '—';
    channel.cells[3].textContent=value ?? '—';
  }
}
function startClock() {
  $('seek').max = pair[$('clock').value].tS.length-1;
  $('seek').value = 0; inspect();
}
function selectCase() {
  const chooser = $('chooser'), n = chooser.selectedIndex;
  $('prev').disabled = n < 1; $('next').disabled = n >= chooser.length-1;
  $('detail').hidden = n < 0; $('empty').hidden = n >= 0;
  if (n < 0) { $('empty').textContent = '没有符合筛选条件的工况。'; return; }
  const entry = cases[chooser.value], c = entry.case;
  pair = read('pair'+chooser.value);
  $('caseName').textContent = entry.title; $('caseId').textContent = historical ? '' : c.id ?? '';
  badge($('verdict'),entry.status);
  $('caseReasons').replaceChildren();
  for (const reason of new Set(pair.reasons)) add($('caseReasons'),'li',String(reason));
  metrics(pair);
  markers = []; raw = []; $('plots').replaceChildren(); $('raw').replaceChildren();
  const clocks = [pair.simulation.tS,pair.reference.tS];
  const invalid = clocks.some(times => times.some((t,i)=>!Number.isFinite(t) || (i && times[i-1]>=t)));
  $('curves').hidden = invalid || clocks.every(times=>!times.length);
  $('noData').textContent = invalid ? '采样时间缺失或顺序异常，已停用曲线。' :
    $('curves').hidden ? '此工况没有可绘制的采样记录。' : '';
  if ($('curves').hidden) return;
  const missing=pair.simulation.breaks.length+pair.reference.breaks.length;
  $('gaps').textContent=missing ? '时间轴存在 '+missing+' 处采样中断，已断开相应曲线。' : '';
  for (const src of [pair.simulation,pair.reference]) src.breaks=new Set(src.breaks);
  $('sizes').textContent = sourceNames.simulation+' '+clocks[0].length+' 点　参考 '+clocks[1].length+' 点';
  clocks.forEach((times,i)=>{ $('clock').options[i].disabled = !times.length; });
  $('clock').selectedIndex = clocks[0].length ? 0 : 1;
  const live = clocks.filter(times=>times.length);
  domain = [Math.min(...live.map(t=>t[0])),Math.max(...live.map(t=>t[t.length-1]))];
  if (domain[1] === domain[0]) { domain[0]-=.5; domain[1]+=.5; }
  for (const signal of series) {
    if (historical && !['speedMps','distanceM'].includes(signal[2])) continue;
    chart(signal,['brake','emergency'].includes(c.maneuver));
  }
  startClock();
}
function filter() {
  const select = $('chooser'); select.replaceChildren();
  cases.forEach(({case:c,status,title},i)=>{
    if ($('kind').value && c.maneuver!==$('kind').value || $('state').value && status!==$('state').value ||
        $('split').value && c.split!==$('split').value) return;
    add(select,'option', (i+1)+' · '+title+' · '+(verdicts.get(status) ?? '待核实')).value = i;
  });
  selectCase();
}
if (cases.length) {
  $('panel').hidden = false;
  $('subset').hidden = !cases.some(item=>item.case.split);
  $('modelNote').hidden = historical;
  for (const [key,label] of kinds) if(cases.some(item=>item.case.maneuver===key)) add($('kind'),'option',label).value=key;
  for (const [key,label] of verdicts) add($('state'),'option',label).value=key;
  $('kind').onchange = $('state').onchange = $('split').onchange = filter;
  $('chooser').onchange = selectCase;
  $('prev').onclick = () => { $('chooser').selectedIndex--; selectCase(); };
  $('next').onclick = () => { $('chooser').selectedIndex++; selectCase(); };
  $('clock').onchange = startClock;
  $('back').onclick = () => { $('seek').stepDown(); inspect(); };
  $('forward').onclick = () => { $('seek').stepUp(); inspect(); };
  $('seek').oninput = inspect;
  filter();
}
"""
