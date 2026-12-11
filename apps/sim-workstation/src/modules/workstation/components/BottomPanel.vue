<template>
  <section
    class="bottom-panel"
    :style="{ height: ws.bottomCollapsed ? '42px' : `${ws.bottomHeight}px` }"
    data-testid="bottom-panel"
  >
    <div
      class="bottom-drag"
      role="separator"
      aria-orientation="horizontal"
      aria-label="拖动调整底部面板高度"
      tabindex="0"
      data-testid="bottom-drag"
      @pointerdown="onDragStart"
      @keydown="onDragKey"
    />
    <!-- P14：WS 断线重连提示（绝不显示假的“连接成功”；失败可手动立即重连）。 -->
    <div v-if="sim.wsReconnecting" class="reconnect-banner" data-testid="reconnect-banner">
      <span>连接中断——重连中…</span>
      <span v-if="sim.wsMissedFrames > 0" class="note">已确认缺失 {{ sim.wsMissedFrames }} 帧（标记缺失，不补造）</span>
      <AwButton size="small" @click="sim.reconnectNow()">立即重连</AwButton>
    </div>
    <div class="bottom-head">
      <AwTabs v-model="ws.bottomTab" :tabs="BOTTOM_TABS" class="bottom-tabs">
        <template #timeline>
          <div class="tab-body">
            <div class="timeline-row">
              <span>仿真时间 <b>{{ sim.simTime.toFixed(1) }}s</b></span>
              <span>帧 <b>{{ sim.state?.frameId ?? '—' }}</b></span>
              <span>状态 <b>{{ sim.state?.status ?? '—' }}</b></span>
              <span class="note">时间轴显示当前运行进度；归档回放见“回放”页签。</span>
            </div>
            <div class="timeline-track" aria-label="事件时间轴">
              <span
                v-for="e in timelineEvents"
                :key="e.id"
                class="timeline-marker"
                :class="{ selected: sim.selectedMonitorEvent?.id === e.id }"
                :style="{ left: `${e.left}%` }"
                :title="`${e.time.toFixed(1)}s · ${e.type} — ${e.message}`"
                role="button"
                tabindex="0"
                @click="onSelectMonitorEvent(e)"
                @keydown.enter="onSelectMonitorEvent(e)"
              />
            </div>
            <div class="timeline-scale"><span>{{ windowStart.toFixed(0) }}s</span><span>当前 {{ sim.simTime.toFixed(1) }}s</span></div>
          </div>
        </template>
        <template #replay>
          <div class="tab-body replay-tab" data-testid="replay-tab">
            <!-- P15 回放：回放中显示播放器，否则显示归档列表。 -->
            <CarlaReplayViewer v-if="nativeReplayId && !sim.replayActive" :run-id="nativeReplayId" @close="nativeReplayId = null" />
            <div v-else-if="sim.replayActive" class="replay-player">
              <div class="replay-head">
                <AwStatusTag status="warning" label="回放" />
                <span>{{ sim.replayLabel }}</span>
                <span class="note">回放数据，非实时</span>
                <span v-if="sim.replaySummary?.truncated" class="note replay-warn"
                  >记录已截断（仅前 {{ sim.replayTotalFrames }} 帧）</span
                >
                <AwButton size="small" @click="sim.exitReplay()">退出回放</AwButton>
              </div>
              <div class="replay-controls">
                <AwButton size="small" @click="sim.toggleReplay()">{{
                  sim.replayPlaying ? '暂停' : '播放'
                }}</AwButton>
                <AwButton size="small" :disabled="sim.replayIndex <= 0" @click="sim.stepReplayFrame(-1)"
                  >上一帧</AwButton
                >
                <AwButton
                  size="small"
                  :disabled="sim.replayIndex >= sim.replayTotalFrames - 1"
                  @click="sim.stepReplayFrame(1)"
                  >下一帧</AwButton
                >
                <label class="ctl"
                  >倍速
                  <AwSelect
                    :model-value="sim.replaySpeed"
                    :options="replaySpeedOptions"
                    size="small"
                    aria-label="回放倍速"
                    @change="onReplaySpeed"
                  />
                </label>
                <span
                  >t={{ replayCurrentTime.toFixed(1) }}s / {{ sim.replayDuration.toFixed(1) }}s · 帧
                  {{ sim.replayIndex + 1 }}/{{ sim.replayTotalFrames }}</span
                >
              </div>
              <div class="replay-track" aria-label="回放时间轴">
                <input
                  type="range"
                  :min="0"
                  :max="Math.max(0, sim.replayTotalFrames - 1)"
                  :value="sim.replayIndex"
                  aria-label="回放进度"
                  data-testid="replay-seek"
                  @input="onReplaySeek"
                />
                <span
                  v-for="g in sim.replayGaps"
                  :key="`${g.fromFrameId}-${g.toFrameId}`"
                  class="replay-gap"
                  :style="gapStyle(g)"
                  :title="`帧 ${g.fromFrameId}–${g.toFrameId}：该段无记录`"
                />
              </div>
              <div v-if="sim.replayGaps.length" class="note">灰色段为缺失帧（该段无记录，不插值）</div>
              <div v-if="sim.replayError" class="note replay-warn">{{ sim.replayError }}</div>
            </div>
            <div v-else class="replay-list">
              <div class="replay-head">
                <span class="note">归档回放（仅终态 Run）</span>
                <AwButton size="small" @click="onRefreshReplayList">刷新</AwButton>
              </div>
              <div v-if="sim.replayListStatus === 'loading'" class="empty">加载中…</div>
              <div v-else-if="sim.replayListStatus === 'error'" class="empty">
                回放列表加载失败：{{ sim.replayListError }}
              </div>
              <div v-else-if="!sim.replayList.length" class="empty">暂无可回放的 Run</div>
              <template v-else-if="sim.replayList.length">
                <div
                  v-for="r in sim.replayList"
                  :key="r.runId"
                  class="log-row replay-row"
                  data-testid="replay-row"
                >
                  <span>{{ r.scenarioName ?? r.scenarioId ?? '未命名场景' }} {{ r.version ?? '' }}</span>
                  <AwStatusTag
                    :status="
                      r.terminalState === 'COMPLETED'
                        ? 'success'
                        : r.terminalState === 'FAILED'
                          ? 'danger'
                          : 'info'
                    "
                    :label="r.terminalState"
                  />
                  <span class="note"
                    >{{ r.durationSec != null ? `${r.durationSec.toFixed(1)}s` : '—' }} ·
                    {{ r.frameCount }} 帧</span
                  >
                  <span v-if="r.truncated" class="note replay-warn">已截断</span>
                  <span v-if="r.gapCount > 0" class="note">缺失 {{ r.gapCount }} 段</span>
                  <AwTooltip :content="sim.replayBlockedReason || '加载并回放该 Run'">
                    <AwButton
                      size="small"
                      variant="primary"
                      :disabled="!!sim.replayBlockedReason"
                      @click="onLoadReplay(r)"
                      >{{ r.recording?.source === 'carla-gateway' ? '查看 CARLA 遥测' : '回放' }}</AwButton
                    >
                  </AwTooltip>
                  <AwButton size="small" @click="onDeleteReplay(r.runId)">删除</AwButton>
                </div>
              </template>
              <div v-if="sim.replayError" class="note replay-warn">{{ sim.replayError }}</div>
            </div>
          </div>
        </template>
        <template #run>
          <div class="tab-body run-tab">
            <!-- P13：Run 状态与绑定版本（无 Run 时明确显示“未创建 Run”）。 -->
            <div class="run-status" data-testid="run-status">
              <template v-if="sim.runRecord">
                <AwStatusTag :status="runTagStatus" :label="sim.runStateText" />
                <span>{{ sim.runBindingLabel }}</span>
                <AwStatusTag v-if="sim.isDemoRun" status="warning" label="演示" />
                <!-- P14：COMPLETED 也显示完成原因（计划时长到达，A94）；FAILED 沿用。 -->
                <span v-if="sim.runRecord.state === 'FAILED' || sim.runRecord.state === 'COMPLETED'" class="run-reason">{{
                  sim.runRecord.stateReason
                }}</span>
                <span
                  v-if="sim.runRecord.state === 'CREATED' && sim.runRecord.precheck && !sim.runRecord.precheck.passed"
                  class="run-reason"
                  >校验未通过：{{
                    sim.runRecord.precheck.checks
                      .filter((c) => !c.passed)
                      .map((c) => c.name)
                      .join('、')
                  }}</span
                >
              </template>
              <span v-else class="muted">未创建 Run</span>
            </div>
            <div class="run-buttons">
              <AwButton size="small" @click="sim.toggleConnect()">{{
                sim.connected ? '断开' : '连接'
              }}</AwButton>
              <AwTooltip :content="startTooltip">
                <AwButton size="small" variant="primary" :disabled="!canStartClick" @click="onStartClick">{{
                  sim.isPaused ? '继续' : '运行'
                }}</AwButton>
              </AwTooltip>
              <AwTooltip :content="sim.runDisabledReason('pause') || '暂停运行'">
                <AwButton size="small" :disabled="!sim.canPause" @click="onPauseClick">暂停</AwButton>
              </AwTooltip>
              <AwTooltip :content="sim.runDisabledReason('resume') || '恢复运行'">
                <AwButton size="small" :disabled="!sim.canResume" @click="onResumeClick">恢复</AwButton>
              </AwTooltip>
              <AwTooltip :content="sim.runDisabledReason('step') || '单步执行'">
                <AwButton size="small" :disabled="!sim.canStep" @click="onStepClick">单步</AwButton>
              </AwTooltip>
              <AwTooltip :content="sim.runDisabledReason('stop') || '停止运行'">
                <AwButton size="small" :disabled="!sim.canStop" @click="onStopClick">停止</AwButton>
              </AwTooltip>
              <AwTooltip :content="sim.runDisabledReason('restart') || '重启（复用绑定快照与配置）'">
                <AwButton size="small" :disabled="!sim.canRestart" @click="onRestartClick">重启</AwButton>
              </AwTooltip>
              <AwTooltip v-if="sim.canRetry" content="重试 FAILED 的 Run（重新校验并初始化）">
                <AwButton size="small" @click="onRetryClick">重试</AwButton>
              </AwTooltip>
            </div>
            <!-- P13：手动触发（trigger type 为 manual 的参与者，仅 RUNNING/PAUSED 可用）。 -->
            <div v-if="sim.manualWaiting.length" class="run-trigger" data-testid="run-manual-trigger">
              <span class="note">等待手动触发：</span>
              <span v-for="p in sim.manualWaiting" :key="p.id" class="trigger-item">
                {{ p.kind === 'pedestrian' ? '行人' : '自行车' }} {{ p.id }}
                <AwTooltip :content="sim.runDisabledReason('trigger') || '触发该参与者开始运动'">
                  <AwButton size="small" :disabled="!sim.canTriggerManual" @click="onTriggerClick(p.id)"
                    >手动触发</AwButton
                  >
                </AwTooltip>
              </span>
            </div>
            <div class="run-config">
              <label class="ctl"
                >NPC
                <AwInput
                  :model-value="sim.npcCount"
                  type="number"
                  size="small"
                  aria-label="NPC 数量"
                  @change="onNpcCount"
                />
              </label>
              <label class="ctl"
                >Seed
                <AwInput
                  :model-value="sim.seed"
                  type="number"
                  size="small"
                  aria-label="随机种子"
                  @change="onSeed"
                />
              </label>
              <label class="ctl"
                >Time scale
                <AwSlider
                  :model-value="sim.timeScale"
                  :min="0.25"
                  :max="4"
                  :step="0.25"
                  aria-label="时间倍率"
                  @change="onTimeScale"
                />
                {{ sim.timeScale }}×
              </label>
              <!-- P14：计划时长（仿真秒；空 = 不自动完成，A94）。运行中不可改。 -->
              <label class="ctl"
                >计划时长
                <AwInput
                  :model-value="sim.durationSec ?? ''"
                  type="number"
                  size="small"
                  aria-label="计划时长（秒）"
                  placeholder="空=不自动完成"
                  :disabled="!durationEditable"
                  @change="onDuration"
                />
                <span class="note">秒（1–3600）</span>
              </label>
              <AwButton size="small" variant="primary" @click="sim.applyTraffic()">Apply (restart)</AwButton>
            </div>
            <div class="run-config">
              <label class="ctl"
                >控制模式
                <AwSelect
                  :model-value="sim.controlMode"
                  :options="controlOptions"
                  size="small"
                  aria-label="控制模式"
                  @change="onControlMode"
                />
              </label>
              <label class="ctl"
                >限速
                <AwSlider
                  :model-value="sim.velocityLimit"
                  :min="0"
                  :max="120"
                  aria-label="限速"
                  @change="sim.setVelocityLimit"
                />
                {{ sim.velocityLimit }} km/h
              </label>
              <span class="note">交通配置修改后点 Apply 以新 Run 应用，并标记场景未保存。</span>
            </div>
          </div>
        </template>
        <template #curves>
          <div class="tab-body">
            <!-- P14：实时曲线（WS 遥测真值；仅 RUNNING 采样，PAUSED 冻结，STOPPED 保留最后一段）。 -->
            <!-- P15：回放时同一组件显示记录的遥测采样，明确标“回放数据”，不与实时混淆。 -->
            <div class="curve-head">
              <span v-if="sim.replayActive" class="note">速度 / 加速度 / 转向角（回放数据：录制遥测，非实时）</span>
              <span v-else class="note">速度 / 加速度 / 转向角（WS 遥测真值，环形缓存 300 点）</span>
              <AwStatusTag v-if="sim.replayActive" status="warning" label="回放" />
              <AwStatusTag v-else-if="sim.isDemoRun" status="warning" label="演示" />
              <span v-if="sim.wsMissedFrames > 0" class="note">缺失 {{ sim.wsMissedFrames }} 帧</span>
              <span v-if="sim.runState === 'PAUSED'" class="note">已暂停：曲线冻结</span>
              <AwButton
                size="small"
                :aria-pressed="curvePaused"
                :aria-label="curvePaused ? '恢复曲线采样' : '暂停查看曲线'"
                @click="curvePaused = !curvePaused"
              >
                {{ curvePaused ? '恢复采样' : '暂停查看' }}
              </AwButton>
            </div>
            <CurveChart :points="displayCurvePoints" />
          </div>
        </template>
        <template #events>
          <div class="tab-body scroll">
            <!-- P14：事件时间轴（仿真事件 + Run 状态转换；按类型过滤；点击定位到对应帧的数据）。 -->
            <div class="event-filters" data-testid="event-filters">
              <AwButton
                v-for="f in MONITOR_EVENT_FILTERS"
                :key="f.key"
                size="small"
                :variant="eventFilter === f.key ? 'primary' : 'default'"
                :aria-pressed="eventFilter === f.key"
                @click="eventFilter = f.key"
              >
                {{ f.label }}
              </AwButton>
              <span class="note">{{ filteredMonitorEvents.length }} 条</span>
              <!-- P15：回放时事件列表显示归档记录的事件，点击定位到对应帧。 -->
              <span v-if="sim.replayActive" class="note">回放事件（归档记录；点击定位到对应帧）</span>
            </div>
            <div v-if="!filteredMonitorEvents.length" class="empty">暂无事件</div>
            <div
              v-for="e in eventList"
              :key="e.id"
              class="log-row event-row"
              :class="{ selected: sim.selectedMonitorEvent?.id === e.id }"
              role="button"
              tabindex="0"
              @click="onSelectMonitorEvent(e)"
              @keydown.enter="onSelectMonitorEvent(e)"
            >
              <span class="log-time">{{ e.time != null ? `${e.time.toFixed(1)}s` : formatTime(e.wallAt ?? '') }}</span>
              <span>{{ e.frame != null ? `帧 ${e.frame}` : '—' }}</span>
              <AwStatusTag :status="eventStatus(e.type)" :label="e.type" />
              <span>{{ e.message }}</span>
            </div>
            <div v-if="sim.selectedMonitorEvent" class="event-detail" data-testid="event-detail">
              <div class="k">已选事件：{{ sim.selectedMonitorEvent.type }}</div>
              <div>时间 {{ selectedEventTimeText }} · {{ selectedEventFrameText }}</div>
              <div>{{ sim.selectedMonitorEvent.message }}</div>
              <div v-if="selectedCurveSample">
                最近曲线采样：t={{ selectedCurveSample.point.t.toFixed(1) }}s（差
                {{ selectedCurveSample.delta.toFixed(2) }}s）· 速度
                {{ selectedCurveSample.point.speed.toFixed(1) }} m/s · 加速度
                {{ selectedCurveSample.point.accel.toFixed(2) }} m/s² · 转向
                {{ selectedCurveSample.point.steer.toFixed(2) }} rad
              </div>
              <div v-else-if="sim.selectedMonitorEvent.time != null" class="note">
                已超出曲线缓存窗口（无对应帧数据）
              </div>
              <div v-else class="note">Run 状态转换无仿真时间/帧号</div>
            </div>
          </div>
        </template>
        <template #logs>
          <div class="tab-body scroll">
            <div v-if="!sim.logs.length" class="empty">暂无日志</div>
            <div v-for="(l, i) in logList" :key="i" class="log-row">
              <span class="log-time">{{ formatTime(l.time) }}</span>
              <AwStatusTag
                :status="l.level === 'error' ? 'danger' : l.level === 'warn' ? 'warning' : 'info'"
                :label="l.level"
              />
              <span>{{ l.message }}</span>
            </div>
          </div>
        </template>
        <template #sensors>
          <div class="tab-body scroll">
            <!-- P14：传感器数据面板（真实扫描接口，页签激活且运行时 2 s 刷新；未运行/失败不编造）。 -->
            <div class="sensor-head">
              <span class="note">数据来自真实扫描接口（POST /api/v1/precision/sensors/scan）</span>
              <AwStatusTag v-if="sim.isDemoRun" status="warning" label="演示" />
              <!-- P15：回放中传感器面板仍显示上次实时扫描，明确不是回放数据。 -->
              <span v-if="sim.replayActive" class="note">回放中：以下为上次实时扫描结果，非回放数据</span>
              <span class="note" data-testid="sensor-status">{{ sensorStatusText }}</span>
              <AwButton size="small" :disabled="!sensorRefreshable" @click="sim.refreshSensorScan()">刷新</AwButton>
            </div>
            <div v-if="sim.sensorScanStatus === 'idle'" class="empty">未运行</div>
            <div v-else-if="sim.sensorScanStatus === 'loading' && !sim.sensorScan" class="empty">加载中…</div>
            <div v-else-if="sim.sensorScanStatus === 'error'" class="empty">
              无数据{{ sim.sensorScanError ? `（${sim.sensorScanError}）` : '' }}
            </div>
            <div v-else-if="sim.sensorScan" class="sensor-grid" data-testid="sensor-scan">
              <div class="sensor-card">
                <div class="k">LiDAR（{{ sim.sensorScan.lidar.status }}）</div>
                <div class="v">{{ sim.sensorScan.lidar.points.length }} 点 · {{ sim.sensorScan.lidar.channels }} 线</div>
                <div v-for="b in sensorHistogram" :key="b.label" class="hist-row">
                  <span class="hist-label">{{ b.label }}</span>
                  <span class="hist-bar" :style="{ width: `${histWidth(b.count)}%` }" />
                  <span>{{ b.count }}</span>
                </div>
              </div>
              <div class="sensor-card">
                <div class="k">Camera（{{ sim.sensorScan.camera.status }}）</div>
                <div class="v">{{ sim.sensorScan.camera.detections.length }} 个检测</div>
                <div v-for="d in sim.sensorScan.camera.detections.slice(0, 10)" :key="d.actorId" class="note">
                  {{ d.actorId }} · {{ d.range.toFixed(1) }} m · {{ d.bearingDeg.toFixed(1) }}°
                </div>
                <div v-if="!sim.sensorScan.camera.detections.length" class="note">无检测目标</div>
              </div>
              <div class="sensor-card">
                <div class="k">Radar（{{ sim.sensorScan.radar.status }}）</div>
                <div class="v">{{ sim.sensorScan.radar.detections.length }} 个目标</div>
                <div v-for="d in sim.sensorScan.radar.detections.slice(0, 10)" :key="d.actorId" class="note">
                  {{ d.actorId }} · {{ d.range.toFixed(1) }} m · 径向 {{ d.radialVelocity.toFixed(1) }} m/s
                </div>
                <div v-if="!sim.sensorScan.radar.detections.length" class="note">无目标</div>
              </div>
              <div class="sensor-card">
                <div class="k">GNSS（{{ sim.sensorScan.gnss.status }}）</div>
                <div class="v">
                  {{ sim.sensorScan.gnss.position ? `${sim.sensorScan.gnss.position.x.toFixed(2)}, ${sim.sensorScan.gnss.position.y.toFixed(2)}` : '—' }}
                </div>
                <div class="note">
                  真值 {{ sim.sensorScan.gnss.positionTruth.x.toFixed(2) }},
                  {{ sim.sensorScan.gnss.positionTruth.y.toFixed(2) }}
                </div>
              </div>
              <div class="sensor-card">
                <div class="k">IMU（{{ sim.sensorScan.imu.status }}）{{ sim.isCarla ? ' · CARLA 不支持' : '' }}</div>
                <div class="v">
                  加速度
                  {{ sim.sensorScan.imu.accel ? `${sim.sensorScan.imu.accel.x.toFixed(2)}, ${sim.sensorScan.imu.accel.y.toFixed(2)}` : '—' }}
                  m/s²
                </div>
                <div class="note">
                  真值 {{ sim.sensorScan.imu.accelTruth.x.toFixed(2) }},
                  {{ sim.sensorScan.imu.accelTruth.y.toFixed(2) }} · 陀螺
                  {{ sim.sensorScan.imu.gyro ? `${sim.sensorScan.imu.gyro.z.toFixed(2)}` : '—' }}
                  rad/s（真值 {{ sim.sensorScan.imu.gyroTruth.z.toFixed(2) }}）
                </div>
              </div>
              <div class="sensor-card">
                <div class="k">超声波（{{ sim.sensorScan.ultrasonic.status }}）{{ sim.isCarla ? ' · CARLA 不支持' : '' }}</div>
                <div class="v">
                  {{ sim.sensorScan.ultrasonic.distance != null ? `${sim.sensorScan.ultrasonic.distance.toFixed(2)} m` : '—' }}
                </div>
                <div class="note">
                  目标 {{ sim.sensorScan.ultrasonic.actorId ?? '—' }} · 真值
                  {{ sim.sensorScan.ultrasonic.truthDistance != null ? `${sim.sensorScan.ultrasonic.truthDistance.toFixed(2)} m` : '—' }}
                </div>
              </div>
            </div>
            <div v-if="sim.isCarla" class="note">CARLA 模式：IMU / 超声波不支持（见 P11 能力表）。</div>
          </div>
        </template>
        <template #history>
          <HistoryPanel />
        </template>
      </AwTabs>
      <AwButton
        size="small"
        text
        :aria-label="ws.bottomCollapsed ? '展开底部面板' : '折叠底部面板'"
        @click="ws.bottomCollapsed = !ws.bottomCollapsed"
      >
        {{ ws.bottomCollapsed ? '▴' : '▾' }}
      </AwButton>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import {
  AwButton,
  AwInput,
  AwSelect,
  AwSlider,
  AwStatusTag,
  AwTabs,
  AwTooltip,
  toast,
} from '../../../shared/components'
import type { OptionItem, StatusKind } from '../../../shared/components'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore, BOTTOM_TABS } from '../stores/workstation'
import type { CurvePoint } from '../../simulation/models/types'
import type { MonitorEvent, MonitorEventFilter } from '../../simulation/models/monitor'
import {
  MONITOR_EVENT_FILTERS,
  eventFilterOf,
  lidarHistogram,
  nearestCurveSample,
} from '../../simulation/models/monitor'
// P15：回放倍速档位与缺失帧段类型。
import type { ReplayGap, ReplaySpeed, ReplaySummary } from '../../simulation/models/replay'
import { REPLAY_SPEEDS } from '../../simulation/models/replay'
import CarlaReplayViewer from '../../live-engine/components/CarlaReplayViewer.vue'
import CurveChart from './CurveChart.vue'
import HistoryPanel from './HistoryPanel.vue'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const nativeReplayId = ref<string | null>(null)

// ---- 底部高度拖动（纵向，单位 px；120–480） ----
let dragStartY = 0
let dragStartHeight = 0
function onDragStart(event: PointerEvent) {
  event.preventDefault()
  dragStartY = event.clientY
  dragStartHeight = ws.bottomHeight
  window.addEventListener('pointermove', onDragMove)
  window.addEventListener('pointerup', onDragEnd)
}
function onDragMove(event: PointerEvent) {
  ws.bottomHeight = Math.min(480, Math.max(120, dragStartHeight + (dragStartY - event.clientY)))
}
function onDragEnd() {
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', onDragEnd)
}
function onDragKey(event: KeyboardEvent) {
  if (event.key === 'ArrowUp') {
    event.preventDefault()
    ws.bottomHeight = Math.min(480, ws.bottomHeight + 10)
  } else if (event.key === 'ArrowDown') {
    event.preventDefault()
    ws.bottomHeight = Math.max(120, ws.bottomHeight - 10)
  }
}

// ---- 时间轴（最近 120 s 窗口内的事件标记；P14：用合并后的事件 feed） ----
const WINDOW = 120
const windowStart = computed(() => Math.max(0, sim.simTime - WINDOW))
const timelineEvents = computed(() => {
  const start = windowStart.value
  const now = sim.simTime
  return sim.monitorEvents
    .filter((e): e is MonitorEvent & { time: number } => e.kind === 'sim' && e.time != null && e.time >= start)
    .map((e) => ({
      ...e,
      left: now > start ? ((e.time - start) / (now - start)) * 100 : 100,
    }))
})

// ---- 运行控制 ----
const controlOptions: OptionItem[] = [
  { label: 'Autonomous', value: 'Autonomous' },
  { label: 'Local', value: 'Local' },
  { label: 'Remote', value: 'Remote' },
  { label: 'Stop', value: 'Stop' },
]
// P13：运行按钮按 Run 状态启用（无记录/终态时“运行”创建新 Run 并启动）。
const canStartClick = computed(
  () => sim.connected && (!sim.runRecord || sim.canStart || sim.canResume || sim.canCreateRun),
)
const startTooltip = computed(() => {
  if (!sim.connected) return '未连接引擎'
  if (!sim.runRecord) return '创建 Run 并开始运行'
  if (sim.isPaused) return '继续运行'
  if (sim.canStart) return '开始运行'
  if (sim.canCreateRun) return '创建新 Run 并开始运行'
  return sim.runDisabledReason('start')
})
const runTagStatus = computed(() => {
  switch (sim.runState) {
    case 'RUNNING': case 'READY': return 'success'
    case 'FAILED': return 'danger'
    case 'VALIDATING': case 'INITIALIZING': case 'STOPPING': return 'warning'
    default: return 'info'
  }
})
function toastRunError() {
  if (sim.lastError) toast.show({ message: sim.lastError, type: 'error' })
}
async function onStartClick() {
  if (sim.canResume) {
    if ((await sim.resumeRun()) === null) toastRunError()
  } else if (sim.canStart) {
    if ((await sim.startRunRecord()) === null) toastRunError()
  } else if (!sim.runRecord || sim.canCreateRun) {
    // 无记录或终态：创建新 Run 并启动。
    const record = await sim.createRunRecord()
    if (!record) {
      toastRunError()
      return
    }
    if (record.state !== 'READY') {
      toast.show({ message: record.stateReason, type: 'error' })
      return
    }
    if ((await sim.startRunRecord()) === null) toastRunError()
  } else {
    toast.show({ message: sim.runDisabledReason('start'), type: 'warning' })
  }
}
async function onPauseClick() {
  if ((await sim.pauseRun()) === null) toastRunError()
}
async function onResumeClick() {
  if ((await sim.resumeRun()) === null) toastRunError()
}
async function onStepClick() {
  if ((await sim.stepRun()) === null) toastRunError()
}
async function onStopClick() {
  if ((await sim.stopRun()) === null) toastRunError()
}
async function onRestartClick() {
  if ((await sim.restartRunRecord()) === null) toastRunError()
}
async function onRetryClick() {
  const record = await sim.retryRunRecord()
  if (!record) {
    toastRunError()
    return
  }
  if (record.state === 'READY') toast.show({ message: 'Run 已就绪，可以开始', type: 'success' })
  else toast.show({ message: record.stateReason, type: 'error' })
}
async function onTriggerClick(participantId: string) {
  if (!(await sim.triggerParticipant(participantId))) toastRunError()
}
function onNpcCount(value: string | number) {
  const n = Math.round(Number(value))
  if (!Number.isNaN(n)) sim.npcCount = Math.min(40, Math.max(0, n))
}
function onSeed(value: string | number) {
  const n = Math.round(Number(value))
  if (!Number.isNaN(n)) sim.seed = n
}
function onTimeScale(value: number) {
  sim.timeScale = value
  void sim.applyTimeScale()
}
// P14：计划时长（仿真秒；空 = 不自动完成，A94）。运行中不可改
// （只在创建/启动时生效，后端在 READY 启动时也可覆盖）。
const durationEditable = computed(() => {
  const s = sim.runState
  return s === null || ['READY', 'CREATED', 'STOPPED', 'COMPLETED', 'FAILED'].includes(s)
})
function onDuration(value: string | number) {
  const raw = String(value).trim()
  if (raw === '') {
    sim.durationSec = null
    return
  }
  const n = Number(raw)
  if (Number.isNaN(n) || n < 1 || n > 3600) {
    toast.show({ message: '计划时长须为 1–3600 秒，留空表示不自动完成', type: 'error' })
    return
  }
  sim.durationSec = n
}
function onControlMode(value: string | number | null) {
  if (typeof value === 'string') void sim.setControlMode(value)
}

// ---- 实时曲线：环形缓存（300 点 ≈ 30 s @10 Hz），帧号变化时采样 ----
// P14：仅 RUNNING 采样（PAUSED 冻结，STOPPED/COMPLETED 保留最后一段供查看）；
// 新增加速度序列（与 EgoState.accel 同源）；“暂停查看”只停曲线，不影响仿真。
const curvePoints = ref<CurvePoint[]>([])
const curvePaused = ref(false)
// P15：回放时曲线显示记录的遥测（到当前帧），否则显示实时环形缓存。
const displayCurvePoints = computed<CurvePoint[]>(() =>
  sim.replayActive ? sim.replayCurvePointsUpTo : curvePoints.value,
)
watch(
  () => sim.state?.frameId,
  () => {
    const s = sim.state
    if (!s) return
    // P15：回放时不采样实时曲线（回放帧走 replayCurvePointsUpTo）。
    if (sim.replayActive) return
    if (sim.runState !== 'RUNNING' || curvePaused.value) return
    curvePoints.value.push({ t: s.simulationTime, speed: s.ego.speed, steer: s.ego.steer, accel: s.ego.accel })
    if (curvePoints.value.length > 300) {
      curvePoints.value.splice(0, curvePoints.value.length - 300)
    }
  },
)

// ---- 事件 / 日志 ----
// P14：事件时间轴用 store 的合并 feed（仿真事件 + Run 状态转换），按类型过滤。
// P15：回放时改用归档记录的事件 feed（replayMonitorEvents）。
const eventFilter = ref<MonitorEventFilter>('all')
const filteredMonitorEvents = computed(() => {
  const source = sim.replayActive ? sim.replayMonitorEvents : sim.monitorEvents
  return eventFilter.value === 'all'
    ? source
    : source.filter((e) => eventFilterOf(e) === eventFilter.value)
})
const eventList = computed(() => [...filteredMonitorEvents.value].reverse().slice(0, 100))
function onSelectMonitorEvent(e: MonitorEvent) {
  sim.selectMonitorEvent(e)
  // P15：回放时点击事件跳转到对应帧（暂停后定位）。
  if (sim.replayActive) sim.seekReplayToEvent(e)
}
/** 已选事件对应的最近曲线采样点（点击事件定位到对应帧的数据；回放时用录制遥测）。 */
const selectedCurveSample = computed(() => {
  const e = sim.selectedMonitorEvent
  if (!e || e.time == null) return null
  return nearestCurveSample(displayCurvePoints.value, e.time)
})
const selectedEventTimeText = computed(() => {
  const e = sim.selectedMonitorEvent
  if (!e) return '—'
  return e.time != null ? `${e.time.toFixed(1)}s` : `墙钟 ${formatTime(e.wallAt ?? '')}`
})
const selectedEventFrameText = computed(() => {
  const e = sim.selectedMonitorEvent
  if (!e) return '—'
  return e.frame != null ? `帧 ${e.frame}` : '无帧号'
})

// ---- 传感器数据面板（P14）：真实扫描接口；页签激活且运行时 2 s 自动刷新 ----
const sensorStatusText = computed(() => {
  switch (sim.sensorScanStatus) {
    case 'idle': return '未运行'
    case 'loading': return '加载中…'
    case 'ready': return sim.sensorScan ? `帧 ${sim.sensorScan.frameId} · ${sim.sensorScan.simTime.toFixed(1)}s` : '就绪'
    case 'error': return '无数据'
  }
})
const sensorRefreshable = computed(() => sim.runState === 'RUNNING' || sim.runState === 'PAUSED')
const sensorHistogram = computed(() =>
  sim.sensorScan ? lidarHistogram(sim.sensorScan.lidar.points) : [],
)
function histWidth(count: number): number {
  const max = Math.max(1, ...sensorHistogram.value.map((b) => b.count))
  return Math.round((count / max) * 100)
}
watch(
  () => ws.bottomTab,
  (tab) => {
    if (tab === 'sensors') sim.startSensorPolling()
    else sim.stopSensorPolling()
    // P15：切到回放页签时刷新归档列表（回放中不刷新，以免打断播放）。
    if (tab === 'replay' && !sim.replayActive) void sim.refreshReplayList()
    else if (tab !== 'replay') nativeReplayId.value = null
  },
  { immediate: true },
)

// ---- P15 回放：播放器控件 ----
const replaySpeedOptions: OptionItem[] = REPLAY_SPEEDS.map((s) => ({ label: `${s}×`, value: s }))
const replayCurrentTime = computed(() => sim.replayCurrentFrame?.simTime ?? 0)
/** 缺失帧段在时间轴上的灰色块位置（按仿真时间占比；尾部缺失段 toSimTime 为 null 时到末尾）。 */
function gapStyle(g: ReplayGap): Record<string, string> {
  const total = Math.max(sim.replayDuration, 0.05)
  const from = Math.min(100, Math.max(0, ((g.fromSimTime ?? 0) / total) * 100))
  const to = Math.min(100, Math.max(0, ((g.toSimTime ?? sim.replayDuration) / total) * 100))
  return { left: `${from}%`, width: `${Math.max(0.6, to - from)}%` }
}
function onReplaySeek(event: Event) {
  const target = event.target as HTMLInputElement | null
  if (target) sim.seekReplay(Number(target.value))
}
function onReplaySpeed(value: string | number | null) {
  if (value != null) sim.setReplaySpeed(Number(value) as ReplaySpeed)
}
async function onRefreshReplayList() {
  await sim.refreshReplayList()
}
async function onLoadReplay(replay: ReplaySummary) {
  if (replay.recording?.source === 'carla-gateway') {
    nativeReplayId.value = replay.runId
    return
  }
  if (!(await sim.loadReplay(replay.runId))) {
    toast.show({ message: sim.replayError || '回放加载失败', type: 'error' })
  }
}
async function onDeleteReplay(runId: string) {
  if (!(await sim.deleteReplayEntry(runId))) {
    toast.show({ message: sim.replayError || '删除回放失败', type: 'error' })
  }
}
onUnmounted(() => sim.stopSensorPolling())
const logList = computed(() => [...sim.logs].reverse().slice(0, 200))
function eventStatus(type: string): StatusKind {
  const t = type.toLowerCase()
  if (t.includes('collision') || t.includes('emergency')) return 'danger'
  if (t.includes('near') || t.includes('warn')) return 'warning'
  return 'info'
}
function formatTime(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString('zh-CN', { hour12: false })
}
</script>

<style scoped>
.bottom-panel {
  display: flex;
  flex-direction: column;
  background: var(--aw-color-panel);
  border-top: 1px solid var(--aw-color-border);
  overflow: hidden;
  flex-shrink: 0;
}
.bottom-drag {
  flex: 0 0 6px;
  background: var(--aw-color-border);
  cursor: row-resize;
}
.bottom-drag:hover,
.bottom-drag:focus-visible {
  background: var(--aw-color-primary);
  outline: none;
}
.bottom-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-height: 0;
  flex: 1;
  padding: 0 8px;
}
.bottom-tabs {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.bottom-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.bottom-tabs :deep(.el-tab-pane) {
  height: 100%;
}
.tab-body {
  height: 100%;
  min-height: 0;
  padding: 8px 4px;
  font-size: var(--aw-font-size-md);
  color: var(--aw-color-text-primary);
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow: hidden;
}
.tab-body.scroll {
  overflow-y: auto;
}
.timeline-row {
  display: flex;
  gap: 18px;
  align-items: center;
  flex-wrap: wrap;
}
.timeline-track {
  position: relative;
  height: 10px;
  background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border);
  border-radius: 5px;
}
.timeline-marker {
  position: absolute;
  top: -2px;
  width: 4px;
  height: 14px;
  background: var(--aw-color-warning);
  border-radius: 2px;
}
/* P15 回放：播放器行 + 时间轴（缺失段灰色块）。 */
.replay-tab {
  gap: 8px;
}
.replay-head,
.replay-controls {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.replay-track {
  position: relative;
  display: flex;
  align-items: center;
}
.replay-track input[type='range'] {
  flex: 1;
  width: 100%;
  accent-color: var(--aw-color-primary);
}
.replay-gap {
  position: absolute;
  top: 50%;
  height: 8px;
  transform: translateY(-50%);
  background: var(--aw-color-text-secondary);
  opacity: 0.6;
  border-radius: 2px;
  pointer-events: none;
}
.replay-warn {
  color: var(--aw-color-warning);
}
.replay-row {
  flex-wrap: wrap;
}
.timeline-scale {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: var(--aw-color-text-secondary);
}
.run-tab {
  gap: 10px;
}
.run-buttons,
.run-config {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.ctl {
  display: flex;
  align-items: center;
  gap: 6px;
}
.log-row {
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 3px 0;
  border-bottom: 1px solid var(--aw-color-border);
  font-size: var(--aw-font-size-sm);
}
.log-time {
  color: var(--aw-color-text-secondary);
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}
.empty {
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.sensor-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(180px, 1fr));
  gap: 10px;
}
.sensor-card {
  background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-md);
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sensor-card .k {
  color: var(--aw-color-text-secondary);
  font-size: 11px;
}
.sensor-card .v {
  font-weight: 600;
}
.note {
  color: var(--aw-color-text-secondary);
  font-size: 11px;
}
/* P13：Run 状态行 / 失败原因 / 手动触发区。 */
.run-status {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: var(--aw-font-size-sm);
}
.run-reason {
  color: var(--aw-color-warning);
  font-size: 11px;
}
.run-trigger {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.trigger-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--aw-font-size-sm);
}
/* P14：断线重连横幅 / 曲线头 / 事件过滤与详情 / 传感器面板。 */
.reconnect-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 4px 12px;
  background: color-mix(in srgb, var(--aw-color-warning) 18%, transparent);
  border-bottom: 1px solid var(--aw-color-warning);
  color: var(--aw-color-warning);
  font-size: var(--aw-font-size-sm);
  flex-shrink: 0;
}
.curve-head,
.sensor-head,
.event-filters {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.event-row {
  cursor: pointer;
}
.event-row.selected {
  background: var(--aw-color-panel-secondary);
}
.event-detail {
  border-top: 1px solid var(--aw-color-border);
  padding-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--aw-font-size-sm);
}
.event-detail .k {
  font-weight: 600;
}
.hist-row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--aw-color-text-secondary);
}
.hist-label {
  width: 64px;
  flex-shrink: 0;
}
.hist-bar {
  height: 8px;
  background: var(--aw-color-primary);
  border-radius: 2px;
  min-width: 2px;
}
.timeline-marker {
  cursor: pointer;
}
.timeline-marker.selected {
  background: var(--aw-color-primary);
}
</style>
