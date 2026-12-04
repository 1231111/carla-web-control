<template>
  <AwPanel title="属性" aria-label="属性面板" class="props-panel" data-testid="properties-panel">
    <template #header-actions>
      <AwButton size="small" text aria-label="折叠属性面板" @click="ws.propsCollapsed = true">▸</AwButton>
    </template>
    <AwTabs v-model="tab" :tabs="tabs">
      <template #props>
        <div class="props-body">
          <!-- 场景属性（未选中实体 / 选中分类/地图/路线时） -->
          <template v-if="selection.kind === 'scene'">
            <div class="section-title">场景属性</div>
            <div class="prop-row">
              <span>场景名称</span>
              <AwInput
                :model-value="ws.sceneName"
                size="small"
                aria-label="场景名称"
                @change="onSceneName"
              />
            </div>
            <div class="prop-row"><span>地图</span><b>Town03 · 城市路口</b></div>
            <div class="prop-row"><span>场景版本</span><b>{{ ws.sceneVersion }}</b></div>
            <div class="section-title">环境</div>
            <!-- P13：快照环境待生效——下次 Run 启动时应用（不自动改引擎环境，A86）。 -->
            <p v-if="ws.snapshotEnvPending" class="pending-note" data-testid="snapshot-env-pending">
              快照环境待生效——下次 Run 启动时应用
            </p>
            <div class="prop-row">
              <span>天气</span>
              <AwSelect
                :model-value="sim.env.weather"
                :options="weatherOptions"
                size="small"
                aria-label="天气"
                @change="onWeather"
              />
            </div>
            <div class="prop-row">
              <span>光照</span>
              <AwSelect
                :model-value="sim.env.lighting ?? ''"
                :options="lightingOptions"
                :disabled="sim.isCarla"
                size="small"
                aria-label="光照"
                @change="onLighting"
              />
            </div>
            <p v-if="sim.isCarla" class="note">CARLA 不支持光照配置（光照由天气预设的太阳高度决定）。</p>
            <div class="prop-row">
              <span>时刻</span>
              <AwInput
                :key="`clock-${formKey}`"
                :model-value="sim.env.clockTime ?? ''"
                :disabled="sim.isCarla"
                size="small"
                aria-label="时刻"
                placeholder="HH:MM"
                @change="onClockTime"
              />
            </div>
            <p v-if="sim.isCarla" class="note">CARLA 不支持时刻配置（时间由天气预设决定）。</p>
            <div v-if="fieldErrors.clockTime" class="field-error">{{ fieldErrors.clockTime }}</div>
            <div class="prop-row">
              <span>雾浓度</span>
              <AwSlider
                :model-value="Math.round(sim.env.fog * 100)"
                :min="0"
                :max="100"
                :step="5"
                :disabled="sim.isCarla"
                aria-label="雾浓度"
                @change="onFog"
              />
            </div>
            <div class="prop-row"><span>雾浓度值</span><b>{{ Math.round(sim.env.fog * 100) }}%</b></div>
            <p v-if="sim.isCarla" class="note">CARLA 雾浓度由天气预设反推，不可直接设置。</p>
            <div class="prop-row">
              <span>雨强度</span>
              <AwSlider
                :model-value="Math.round(sim.env.rain * 100)"
                :min="0"
                :max="100"
                :step="5"
                :disabled="sim.isCarla"
                aria-label="雨强度"
                @change="onRain"
              />
            </div>
            <div class="prop-row"><span>雨强度值</span><b>{{ Math.round(sim.env.rain * 100) }}%</b></div>
            <p v-if="sim.isCarla" class="note">CARLA 降雨量由天气预设反推，不可直接设置。</p>
            <div class="prop-row">
              <span>雪强度</span>
              <AwSlider
                :model-value="Math.round(sim.env.snow * 100)"
                :min="0"
                :max="100"
                :step="5"
                :disabled="sim.isCarla"
                aria-label="雪强度"
                @change="onSnow"
              />
            </div>
            <div class="prop-row"><span>雪强度值</span><b>{{ Math.round(sim.env.snow * 100) }}%</b></div>
            <p v-if="sim.isCarla" class="note">CARLA 不支持降雪（无雪天气预设）。</p>
            <div class="prop-row">
              <span>道路状态</span>
              <AwSelect
                :model-value="sim.env.roadState"
                :options="roadStateOptions"
                :disabled="sim.isCarla"
                size="small"
                aria-label="道路状态"
                @change="onRoadState"
              />
            </div>
            <p v-if="sim.isCarla" class="note">CARLA 不支持道路状态配置。</p>
            <div class="prop-row">
              <span>摩擦系数</span>
              <AwSlider
                :model-value="sim.env.friction"
                :min="0.1"
                :max="0.9"
                :step="0.05"
                :disabled="sim.isCarla"
                aria-label="摩擦系数"
                @change="onFriction"
              />
            </div>
            <div class="prop-row"><span>摩擦值</span><b>{{ sim.env.friction.toFixed(2) }}</b></div>
            <p v-if="sim.isCarla" class="note">CARLA 不支持附着系数（无全局摩擦设置）。</p>
            <div v-for="w in envWarnings" :key="w" class="field-warning">{{ w }}</div>
            <div class="prop-row">
              <span>时段</span>
              <AwSelect
                :model-value="sim.env.timeOfDay"
                :options="timeOptions"
                size="small"
                aria-label="时段"
                @change="onTimeOfDay"
              />
            </div>
            <p class="note">环境修改走命令（可撤销），实时下发到引擎（PUT /engine/environment），并标记场景未保存。光照/时刻会派生时段（时刻优先，最后一次编辑获胜）。</p>
            <div class="section-title">
              引擎能力映射
              <AwButton size="small" text :aria-label="capabilityOpen ? '折叠能力映射表' : '展开能力映射表'" @click="capabilityOpen = !capabilityOpen">{{ capabilityOpen ? '▾' : '▸' }}</AwButton>
            </div>
            <div v-if="capabilityOpen" data-testid="capability-table">
              <table class="capability-table">
                <thead><tr><th>能力</th><th>Demo</th><th>CARLA</th><th>说明</th></tr></thead>
                <tbody>
                  <tr v-for="row in ENVIRONMENT_CAPABILITY" :key="row.key">
                    <td>{{ row.label }}</td>
                    <td><span :class="`cap-${row.demo}`">{{ CAPABILITY_LEVEL_LABELS[row.demo] }}</span></td>
                    <td><span :class="`cap-${row.carla}`">{{ CAPABILITY_LEVEL_LABELS[row.carla] }}</span></td>
                    <td class="cap-note">{{ row.note }}</td>
                  </tr>
                </tbody>
              </table>
              <p class="note">降雨/雾会增大 LiDAR/摄像头噪声（P11：噪声 σ ×（1 + 0.5×雨 + 0.5×雾）；雷达/IMU/GNSS/超声波不受影响）。</p>
            </div>
            <div class="section-title">运行状态</div>
            <div class="prop-row"><span>引擎</span><b>{{ sim.engineLabel }}</b></div>
            <div class="prop-row"><span>Run 状态</span><b>{{ sim.state?.status ?? '—' }}</b></div>
            <div class="prop-row"><span>交通车辆</span><b>{{ sim.state?.npcs.length ?? 0 }} 辆</b></div>
            <div class="prop-row"><span>仿真时间</span><b>{{ sim.simTime.toFixed(1) }}s · 帧 {{ sim.state?.frameId ?? '—' }}</b></div>
            <div class="section-title">添加车辆</div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="addModel"
                :options="addModelOptions"
                size="small"
                aria-label="添加车辆模型"
                @change="(v) => { addModel = typeof v === 'string' ? v : '' }"
              />
            </div>
            <div v-if="fieldErrors['add-model']" class="field-error">{{ fieldErrors['add-model'] }}</div>
            <div class="prop-actions">
              <AwButton size="small" variant="primary" @click="onAddVehicle">添加交通车辆</AwButton>
            </div>
            <p class="note">添加的车辆只进工作草稿（可编辑、可撤销），对象树暂不显示，保存（P12）/下次运行后生效。Demo 模式下运行中的车辆数由 npcCount 决定。自车只能有一个，不可再添加。</p>
            <div class="section-title">添加参与者</div>
            <div class="prop-row">
              <span>类型</span>
              <AwSelect
                :model-value="addParticipantKind"
                :options="addParticipantKindOptions"
                size="small"
                aria-label="添加参与者类型"
                @change="(v) => { addParticipantKind = v === 'cyclist' ? 'cyclist' : 'pedestrian'; addParticipantModel = '' }"
              />
            </div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="addParticipantModel"
                :options="addParticipantModelOptions"
                size="small"
                aria-label="添加参与者模型"
                @change="(v) => { addParticipantModel = typeof v === 'string' ? v : '' }"
              />
            </div>
            <div v-if="fieldErrors['add-participant']" class="field-error">{{ fieldErrors['add-participant'] }}</div>
            <div class="prop-actions">
              <AwButton size="small" variant="primary" @click="onAddParticipant">添加参与者</AwButton>
            </div>
            <p class="note">行人/自行车用程序化模型，非真实扫描。添加的参与者只进工作草稿（可编辑、可撤销），对象树暂不显示，下次 Run 启动后生效。默认轨迹为穿行/沿路，默认时间触发。</p>
            <div class="section-title">传感器</div>
            <div v-for="sensor in sensorList" :key="sensor.id" class="prop-row">
              <span>{{ SENSOR_TYPE_LABELS[sensor.type] }}</span>
              <AwButton size="small" text :aria-label="`编辑${SENSOR_TYPE_LABELS[sensor.type]}传感器`" @click="onSelectSensor(sensor)">编辑</AwButton>
            </div>
            <div class="prop-row">
              <span>添加传感器</span>
              <AwSelect
                :model-value="addSensorType"
                :options="addSensorTypeOptions"
                size="small"
                aria-label="添加传感器类型"
                @change="(v) => { addSensorType = (SENSOR_TYPES as readonly string[]).includes(v as string) ? (v as SensorEntity['type']) : 'imu' }"
              />
            </div>
            <div class="prop-actions">
              <AwButton size="small" variant="primary" @click="onAddSensor">添加传感器</AwButton>
            </div>
            <p class="note">传感器挂载/参数/标定在选中后于属性面板编辑（P11）。草稿传感器只进工作草稿（可编辑、可撤销），对象树暂不显示，保存（P12）后生效。</p>
          </template>

          <!-- 自车属性（P08 车辆编辑：模型/位姿/动力学/行为/路线） -->
          <template v-else-if="selection.kind === 'ego' && sim.state">
            <div class="section-title">自车 · {{ sim.isCarla ? 'Tesla Model 3' : 'Ferrari 488' }}</div>
            <div class="prop-row"><span>速度</span><b>{{ (sim.state.ego.speed * 3.6).toFixed(0) }} km/h</b></div>
            <div class="prop-row"><span>转向</span><b>{{ sim.state.ego.steer.toFixed(2) }}</b></div>
            <div class="prop-row"><span>油门 / 刹车</span><b>{{ sim.state.ego.throttle.toFixed(2) }} / {{ sim.state.ego.brake.toFixed(2) }}</b></div>
            <div class="prop-row"><span>挡位</span><b>{{ sim.state.ego.gear }}</b></div>
            <div class="prop-row"><span>加速度</span><b>{{ sim.state.ego.accel.toFixed(2) }} m/s²</b></div>
            <div class="section-title">模型</div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="currentVehicle?.edit.model"
                :options="vehicleModelOptions"
                size="small"
                aria-label="自车模型"
                @change="onModel"
              />
            </div>
            <div v-if="fieldErrors.model" class="field-error">{{ fieldErrors.model }}</div>
            <template v-if="currentVehicle?.modelInfo">
              <div class="prop-row"><span>长度 / 宽度</span><b>{{ fmtDim(currentVehicle.modelInfo.lengthM) }} / {{ fmtDim(currentVehicle.modelInfo.widthM) }}</b></div>
              <div class="prop-row"><span>高度</span><b>{{ fmtDim(currentVehicle.modelInfo.heightM) }}</b></div>
              <div class="prop-row"><span>座位</span><b>{{ currentVehicle.modelInfo.seats ?? '—' }}</b></div>
              <div class="prop-row"><span>动力</span><b>{{ currentVehicle.modelInfo.powertrain ?? '—' }}</b></div>
              <div class="prop-row"><span>来源</span><b>{{ currentVehicle.modelInfo.source }}</b></div>
              <p v-if="currentVehicle.modelInfo.notes" class="note">{{ currentVehicle.modelInfo.notes }}</p>
            </template>
            <div class="section-title">位置 / 姿态</div>
            <div class="prop-row">
              <span>位置 X（m）</span>
              <AwInput
                :key="`pose-x-${formKey}`"
                :model-value="currentVehicle?.pose.x"
                type="number"
                size="small"
                aria-label="位置 X"
                @change="(v) => onPoseField('x', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.x']" class="field-error">{{ fieldErrors['pose.x'] }}</div>
            <div class="prop-row">
              <span>位置 Y（m）</span>
              <AwInput
                :key="`pose-y-${formKey}`"
                :model-value="currentVehicle?.pose.y"
                type="number"
                size="small"
                aria-label="位置 Y"
                @change="(v) => onPoseField('y', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.y']" class="field-error">{{ fieldErrors['pose.y'] }}</div>
            <div class="prop-row">
              <span>偏航角（°）</span>
              <AwInput
                :key="`pose-yaw-${formKey}`"
                :model-value="currentVehicle?.pose.yawDeg"
                type="number"
                size="small"
                aria-label="偏航角"
                @change="(v) => onPoseField('yaw', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.yaw']" class="field-error">{{ fieldErrors['pose.yaw'] }}</div>
            <p class="note">位置在场景边界 ±100 m 内；改动走命令（可撤销），实时更新到视口。</p>
            <div class="section-title">
              动力学参数
              <AwButton size="small" text :aria-label="dynamicsOpen ? '折叠动力学参数' : '展开动力学参数'" @click="dynamicsOpen = !dynamicsOpen">
                {{ dynamicsOpen ? '▾' : '▸' }}
              </AwButton>
            </div>
            <template v-if="dynamicsOpen && currentVehicle?.edit.dynamics">
              <div class="prop-row">
                <span>动力学模型</span>
                <AwSelect
                  :model-value="currentVehicle.edit.dynamicsModel"
                  :options="dynamicsModelOptions"
                  size="small"
                  aria-label="动力学模型"
                  @change="onDynamicsModel"
                />
              </div>
              <template v-for="f in dynamicsFieldList" :key="f.key">
                <div class="prop-row">
                  <span>{{ f.label }}（{{ f.unit }}）</span>
                  <AwInput
                    :key="`dyn-${f.key}-${formKey}`"
                    :model-value="currentVehicle.edit.dynamics[f.key] ?? ''"
                    type="number"
                    size="small"
                    :aria-label="f.label"
                    @change="(v) => onDynamicsField(f.key, v)"
                  />
                </div>
                <div v-if="fieldErrors[`dynamics.${f.key}`]" class="field-error">
                  {{ fieldErrors[`dynamics.${f.key}`] }}
                </div>
              </template>
              <p class="note">范围：质量 &gt;0–10000 kg；轴距 &gt;0.5–10 m；前/后轴距之和须等于轴距；侧偏刚度 &gt;0–500000 N/rad；质心高度 0.05–1.5 m。清空某项恢复默认值。参数为草稿，下次 Run 启动时生效。</p>
            </template>
            <div class="section-title">行为 / 路线</div>
            <div class="prop-row">
              <span>行为</span>
              <AwSelect
                :model-value="currentVehicle?.edit.behavior"
                :options="behaviorOptions"
                size="small"
                aria-label="自车行为"
                @change="onBehavior"
              />
            </div>
            <div v-if="fieldErrors.behavior" class="field-error">{{ fieldErrors.behavior }}</div>
            <div class="prop-row">
              <span>路线</span>
              <AwSelect
                :model-value="currentVehicle?.edit.routeId ?? ''"
                :options="routeOptions"
                size="small"
                aria-label="自车路线"
                @change="onRoute"
              />
            </div>
            <div v-if="fieldErrors.route" class="field-error">{{ fieldErrors.route }}</div>
            <div class="section-title">控制</div>
            <div class="prop-row">
              <span>限速</span>
              <AwSlider
                :model-value="sim.velocityLimit"
                :min="0"
                :max="120"
                aria-label="限速"
                @change="sim.setVelocityLimit"
              />
            </div>
            <div class="prop-row"><span>限速值</span><b>{{ sim.velocityLimit }} km/h</b></div>
            <div class="prop-row">
              <span>控制模式</span>
              <AwSelect
                :model-value="sim.controlMode"
                :options="controlOptions"
                size="small"
                aria-label="控制模式"
                @change="onControlMode"
              />
            </div>
          </template>

          <!-- NPC 属性（P08 车辆编辑：模型/位姿/行为/路线；动力学不适用） -->
          <template v-else-if="selection.kind === 'npc' && selection.npc">
            <div class="section-title">交通车辆 · {{ selection.npc.id }}</div>
            <div class="prop-row"><span>速度</span><b>{{ (selection.npc.speed * 3.6).toFixed(0) }} km/h</b></div>
            <div class="prop-row"><span>尺寸</span><b>{{ selection.npc.length.toFixed(1) }} × {{ selection.npc.width.toFixed(1) }} m</b></div>
            <div class="prop-row">
              <span>颜色</span>
              <span class="color-chip" :style="{ background: selection.npc.color }" />
            </div>
            <div class="section-title">模型</div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="currentVehicle?.edit.model"
                :options="vehicleModelOptions"
                size="small"
                aria-label="交通车辆模型"
                @change="onModel"
              />
            </div>
            <div v-if="fieldErrors.model" class="field-error">{{ fieldErrors.model }}</div>
            <template v-if="currentVehicle?.modelInfo">
              <div class="prop-row"><span>长度 / 宽度</span><b>{{ fmtDim(currentVehicle.modelInfo.lengthM) }} / {{ fmtDim(currentVehicle.modelInfo.widthM) }}</b></div>
              <div class="prop-row"><span>来源</span><b>{{ currentVehicle.modelInfo.source }}</b></div>
              <p v-if="currentVehicle.modelInfo.notes" class="note">{{ currentVehicle.modelInfo.notes }}</p>
            </template>
            <div class="section-title">位置 / 姿态</div>
            <div class="prop-row">
              <span>位置 X（m）</span>
              <AwInput
                :key="`npc-pose-x-${formKey}`"
                :model-value="currentVehicle?.pose.x"
                type="number"
                size="small"
                aria-label="位置 X"
                @change="(v) => onPoseField('x', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.x']" class="field-error">{{ fieldErrors['pose.x'] }}</div>
            <div class="prop-row">
              <span>位置 Y（m）</span>
              <AwInput
                :key="`npc-pose-y-${formKey}`"
                :model-value="currentVehicle?.pose.y"
                type="number"
                size="small"
                aria-label="位置 Y"
                @change="(v) => onPoseField('y', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.y']" class="field-error">{{ fieldErrors['pose.y'] }}</div>
            <div class="prop-row">
              <span>偏航角（°）</span>
              <AwInput
                :key="`npc-pose-yaw-${formKey}`"
                :model-value="currentVehicle?.pose.yawDeg"
                type="number"
                size="small"
                aria-label="偏航角"
                @change="(v) => onPoseField('yaw', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.yaw']" class="field-error">{{ fieldErrors['pose.yaw'] }}</div>
            <div class="section-title">行为 / 路线</div>
            <div class="prop-row">
              <span>行为</span>
              <AwSelect
                :model-value="currentVehicle?.edit.behavior"
                :options="behaviorOptions"
                size="small"
                aria-label="交通车辆行为"
                @change="onBehavior"
              />
            </div>
            <div v-if="fieldErrors.behavior" class="field-error">{{ fieldErrors.behavior }}</div>
            <div class="prop-row">
              <span>路线</span>
              <AwSelect
                :model-value="currentVehicle?.edit.routeId ?? ''"
                :options="routeOptions"
                size="small"
                aria-label="交通车辆路线"
                @change="onRoute"
              />
            </div>
            <div v-if="fieldErrors.route" class="field-error">{{ fieldErrors.route }}</div>
            <div class="section-title">动力学</div>
            <p class="note">NPC 使用运动学跟驰模型，动力学参数不适用（见 A65）。</p>
            <div class="prop-actions">
              <AwButton size="small" :disabled="isLocked" @click="onToggleVisibility">
                {{ isHidden ? '显示' : '隐藏' }}
              </AwButton>
              <AwButton size="small" @click="ws.toggleLock(selection.npc.id)">
                {{ isLocked ? '解锁' : '锁定' }}
              </AwButton>
              <AwButton size="small" variant="primary" @click="onLocate">定位</AwButton>
              <AwButton size="small" variant="danger" :disabled="isLocked" @click="onDeleteNpc">删除</AwButton>
            </div>
            <p class="note">显隐只影响渲染，不影响仿真；已锁定的车辆不可隐藏、不可删除。删除走确认流程（含关联对象），只改工作草稿，保存后生效。定位把 LiDAR 视图平移到该车。</p>
          </template>

          <!-- 草稿车辆属性（P08 添加的车辆；对象树暂不显示，见 A64） -->
          <template v-else-if="selection.kind === 'npc-draft' && selection.vehicle">
            <div class="section-title">草稿车辆 · {{ selection.vehicle.id }}（未保存）</div>
            <div class="section-title">模型</div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="currentVehicle?.edit.model"
                :options="vehicleModelOptions"
                size="small"
                aria-label="草稿车辆模型"
                @change="onModel"
              />
            </div>
            <div v-if="fieldErrors.model" class="field-error">{{ fieldErrors.model }}</div>
            <template v-if="currentVehicle?.modelInfo">
              <div class="prop-row"><span>长度 / 宽度</span><b>{{ fmtDim(currentVehicle.modelInfo.lengthM) }} / {{ fmtDim(currentVehicle.modelInfo.widthM) }}</b></div>
              <div class="prop-row"><span>来源</span><b>{{ currentVehicle.modelInfo.source }}</b></div>
              <p v-if="currentVehicle.modelInfo.notes" class="note">{{ currentVehicle.modelInfo.notes }}</p>
            </template>
            <div class="section-title">位置 / 姿态</div>
            <div class="prop-row">
              <span>位置 X（m）</span>
              <AwInput
                :key="`draft-pose-x-${formKey}`"
                :model-value="currentVehicle?.pose.x"
                type="number"
                size="small"
                aria-label="位置 X"
                @change="(v) => onPoseField('x', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.x']" class="field-error">{{ fieldErrors['pose.x'] }}</div>
            <div class="prop-row">
              <span>位置 Y（m）</span>
              <AwInput
                :key="`draft-pose-y-${formKey}`"
                :model-value="currentVehicle?.pose.y"
                type="number"
                size="small"
                aria-label="位置 Y"
                @change="(v) => onPoseField('y', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.y']" class="field-error">{{ fieldErrors['pose.y'] }}</div>
            <div class="prop-row">
              <span>偏航角（°）</span>
              <AwInput
                :key="`draft-pose-yaw-${formKey}`"
                :model-value="currentVehicle?.pose.yawDeg"
                type="number"
                size="small"
                aria-label="偏航角"
                @change="(v) => onPoseField('yaw', v)"
              />
            </div>
            <div v-if="fieldErrors['pose.yaw']" class="field-error">{{ fieldErrors['pose.yaw'] }}</div>
            <div class="section-title">行为 / 路线</div>
            <div class="prop-row">
              <span>行为</span>
              <AwSelect
                :model-value="currentVehicle?.edit.behavior"
                :options="behaviorOptions"
                size="small"
                aria-label="草稿车辆行为"
                @change="onBehavior"
              />
            </div>
            <div v-if="fieldErrors.behavior" class="field-error">{{ fieldErrors.behavior }}</div>
            <div class="prop-row">
              <span>路线</span>
              <AwSelect
                :model-value="currentVehicle?.edit.routeId ?? ''"
                :options="routeOptions"
                size="small"
                aria-label="草稿车辆路线"
                @change="onRoute"
              />
            </div>
            <div v-if="fieldErrors.route" class="field-error">{{ fieldErrors.route }}</div>
            <div class="section-title">动力学</div>
            <p class="note">NPC 使用运动学跟驰模型，动力学参数不适用（见 A65）。</p>
            <div class="prop-actions">
              <AwButton size="small" variant="danger" @click="onDeleteDraftVehicle">删除草稿车辆</AwButton>
            </div>
            <p class="note">草稿车辆未进实时运行，不出现在对象树与视口中；保存（P12）/下次运行后生效。全部编辑走命令（可撤销）。</p>
          </template>

          <!-- 实时参与者属性（P09：行人/自行车；模型/位姿/速度/行为/轨迹/触发） -->
          <template v-else-if="selection.kind === 'participant' && selection.participant">
            <div class="section-title">{{ currentParticipant?.kind === 'cyclist' ? '自行车' : '行人' }} · {{ selection.participant.id }}</div>
            <div class="prop-row"><span>实时状态</span><b>{{ participantStatusLabel(selection.participant) }}</b></div>
            <div class="prop-row"><span>速度</span><b>{{ (selection.participant.speed * 3.6).toFixed(1) }} km/h</b></div>
            <div class="prop-row"><span>航点进度</span><b>{{ participantProgress(selection.participant) }}</b></div>
            <div class="section-title">模型</div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="currentParticipant?.edit.model"
                :options="participantModelOptions"
                size="small"
                aria-label="参与者模型"
                @change="onParticipantModel"
              />
            </div>
            <div v-if="fieldErrors['participant.model']" class="field-error">{{ fieldErrors['participant.model'] }}</div>
            <template v-if="currentParticipant?.modelInfo">
              <div class="prop-row"><span>来源</span><b>{{ currentParticipant.modelInfo.source }}</b></div>
              <p v-if="currentParticipant.modelInfo.notes" class="note">{{ currentParticipant.modelInfo.notes }}</p>
            </template>
            <div class="section-title">位置 / 姿态</div>
            <div class="prop-row">
              <span>位置 X（m）</span>
              <AwInput
                :key="`part-pose-x-${formKey}`"
                :model-value="currentParticipant?.pose.x"
                type="number"
                size="small"
                aria-label="参与者位置 X"
                @change="(v) => onParticipantPoseField('x', v)"
              />
            </div>
            <div v-if="fieldErrors['participant.pose.x']" class="field-error">{{ fieldErrors['participant.pose.x'] }}</div>
            <div class="prop-row">
              <span>位置 Y（m）</span>
              <AwInput
                :key="`part-pose-y-${formKey}`"
                :model-value="currentParticipant?.pose.y"
                type="number"
                size="small"
                aria-label="参与者位置 Y"
                @change="(v) => onParticipantPoseField('y', v)"
              />
            </div>
            <div v-if="fieldErrors['participant.pose.y']" class="field-error">{{ fieldErrors['participant.pose.y'] }}</div>
            <div class="prop-row">
              <span>偏航角（°）</span>
              <AwInput
                :key="`part-pose-yaw-${formKey}`"
                :model-value="currentParticipant?.pose.yawDeg"
                type="number"
                size="small"
                aria-label="参与者偏航角"
                @change="(v) => onParticipantPoseField('yaw', v)"
              />
            </div>
            <div v-if="fieldErrors['participant.pose.yaw']" class="field-error">{{ fieldErrors['participant.pose.yaw'] }}</div>
            <div class="section-title">速度 / 行为</div>
            <div class="prop-row">
              <span>速度（m/s）</span>
              <AwInput
                :key="`part-speed-${formKey}`"
                :model-value="currentParticipant?.edit.speedMps"
                type="number"
                size="small"
                aria-label="参与者速度"
                @change="onParticipantSpeed"
              />
            </div>
            <div v-if="fieldErrors['participant.speedMps']" class="field-error">{{ fieldErrors['participant.speedMps'] }}</div>
            <p class="note">速度上限：行人 3 m/s，自行车 10 m/s；超范围拒绝并恢复旧值。</p>
            <div class="prop-row">
              <span>行为</span>
              <AwSelect
                :model-value="currentParticipant?.edit.behavior"
                :options="participantBehaviorOptions"
                size="small"
                aria-label="参与者行为"
                @change="onParticipantBehavior"
              />
            </div>
            <div v-if="fieldErrors['participant.behavior']" class="field-error">{{ fieldErrors['participant.behavior'] }}</div>
            <div class="section-title">轨迹（航点）</div>
            <div v-if="!currentParticipant || currentParticipant.edit.trajectory.length === 0" class="prop-row">
              <span>航点</span><b>无轨迹（静止）</b>
            </div>
            <div v-for="(wp, i) in currentParticipant?.edit.trajectory ?? []" :key="`wp-${i}-${formKey}`" class="waypoint-row">
              <span class="waypoint-index">{{ i + 1 }}</span>
              <AwInput
                :model-value="wp.x"
                type="number"
                size="small"
                :aria-label="`航点 ${i + 1} X`"
                @change="(v) => onWaypointField(i, 'x', v)"
              />
              <AwInput
                :model-value="wp.y"
                type="number"
                size="small"
                :aria-label="`航点 ${i + 1} Y`"
                @change="(v) => onWaypointField(i, 'y', v)"
              />
              <AwButton size="small" text aria-label="航点上移" :disabled="i === 0" @click="onMoveWaypoint(i, -1)">↑</AwButton>
              <AwButton size="small" text aria-label="航点下移" :disabled="i === (currentParticipant?.edit.trajectory.length ?? 0) - 1" @click="onMoveWaypoint(i, 1)">↓</AwButton>
              <AwButton size="small" text aria-label="删除航点" @click="onRemoveWaypoint(i)">✕</AwButton>
            </div>
            <div v-if="fieldErrors['participant.trajectory']" class="field-error">{{ fieldErrors['participant.trajectory'] }}</div>
            <div class="prop-actions">
              <AwButton size="small" @click="onAddWaypoint">添加航点</AwButton>
            </div>
            <p class="note">轨迹预览折线显示在驾驶视口中（琥珀色）。空轨迹表示参与者静止。</p>
            <div class="section-title">触发条件</div>
            <div class="prop-row">
              <span>触发类型</span>
              <AwSelect
                :model-value="String(currentParticipant?.edit.trigger.type ?? 'none')"
                :options="triggerTypeOptions"
                size="small"
                aria-label="触发类型"
                @change="onParticipantTriggerType"
              />
            </div>
            <div v-if="currentParticipant?.edit.trigger.type === 'time'" class="prop-row">
              <span>启动时间（s）</span>
              <AwInput
                :key="`part-trig-time-${formKey}`"
                :model-value="(currentParticipant.edit.trigger.atSeconds as number | undefined) ?? 0"
                type="number"
                size="small"
                aria-label="触发时间"
                @change="onParticipantTriggerTime"
              />
            </div>
            <div v-if="currentParticipant?.edit.trigger.type === 'distance'" class="prop-row">
              <span>触发距离（m）</span>
              <AwInput
                :key="`part-trig-dist-${formKey}`"
                :model-value="(currentParticipant.edit.trigger.withinM as number | undefined) ?? 5"
                type="number"
                size="small"
                aria-label="触发距离"
                @change="onParticipantTriggerDistance"
              />
            </div>
            <div v-if="fieldErrors['participant.trigger']" class="field-error">{{ fieldErrors['participant.trigger'] }}</div>
            <p v-if="currentParticipant?.edit.trigger.type === 'manual'" class="note">手动触发在 P09 无触发动作，参与者将保持等待（见 A68）。</p>
            <p v-if="currentParticipant?.edit.trigger.type === 'distance'" class="note">距离触发：与自车的距离 ≤ 该值时启动。</p>
            <p class="note">事件触发（信号灯/碰撞）暂不支持——触发条件只有立即启动/时间/距离/手动四种。</p>
            <div class="section-title">终点行为</div>
            <div class="prop-row">
              <span>到达终点后</span>
              <AwSelect
                :model-value="currentParticipant?.edit.loop ? 'loop' : 'stop'"
                :options="loopOptions"
                size="small"
                aria-label="终点行为"
                @change="onParticipantLoop"
              />
            </div>
            <div class="prop-actions">
              <AwButton size="small" :disabled="isLocked" @click="onToggleVisibility">
                {{ isHidden ? '显示' : '隐藏' }}
              </AwButton>
              <AwButton size="small" @click="ws.toggleLock(selection.participant.id)">
                {{ isLocked ? '解锁' : '锁定' }}
              </AwButton>
              <AwButton size="small" variant="primary" @click="onLocate">定位</AwButton>
              <AwButton size="small" variant="danger" :disabled="isLocked" @click="onDeleteParticipant">删除</AwButton>
            </div>
            <p class="note">显隐只影响渲染，不影响仿真；已锁定的参与者不可隐藏、不可删除。删除走确认流程（含关联对象），只改工作草稿，保存后生效。定位把 LiDAR 视图平移到该参与者。参与者编辑走命令（可撤销），下次 Run 启动生效。</p>
          </template>

          <!-- 草稿参与者属性（P09 添加的行人/自行车；对象树暂不显示，见 A64） -->
          <template v-else-if="selection.kind === 'participant-draft' && selection.participant">
            <div class="section-title">{{ currentParticipant?.kind === 'cyclist' ? '草稿自行车' : '草稿行人' }} · {{ selection.participant.id }}（未保存）</div>
            <div class="section-title">模型</div>
            <div class="prop-row">
              <span>模型</span>
              <AwSelect
                :model-value="currentParticipant?.edit.model"
                :options="participantModelOptions"
                size="small"
                aria-label="草稿参与者模型"
                @change="onParticipantModel"
              />
            </div>
            <div v-if="fieldErrors['participant.model']" class="field-error">{{ fieldErrors['participant.model'] }}</div>
            <template v-if="currentParticipant?.modelInfo">
              <div class="prop-row"><span>来源</span><b>{{ currentParticipant.modelInfo.source }}</b></div>
              <p v-if="currentParticipant.modelInfo.notes" class="note">{{ currentParticipant.modelInfo.notes }}</p>
            </template>
            <div class="section-title">位置 / 姿态</div>
            <div class="prop-row">
              <span>位置 X（m）</span>
              <AwInput
                :key="`draft-part-pose-x-${formKey}`"
                :model-value="currentParticipant?.pose.x"
                type="number"
                size="small"
                aria-label="草稿参与者位置 X"
                @change="(v) => onParticipantPoseField('x', v)"
              />
            </div>
            <div v-if="fieldErrors['participant.pose.x']" class="field-error">{{ fieldErrors['participant.pose.x'] }}</div>
            <div class="prop-row">
              <span>位置 Y（m）</span>
              <AwInput
                :key="`draft-part-pose-y-${formKey}`"
                :model-value="currentParticipant?.pose.y"
                type="number"
                size="small"
                aria-label="草稿参与者位置 Y"
                @change="(v) => onParticipantPoseField('y', v)"
              />
            </div>
            <div v-if="fieldErrors['participant.pose.y']" class="field-error">{{ fieldErrors['participant.pose.y'] }}</div>
            <div class="prop-row">
              <span>偏航角（°）</span>
              <AwInput
                :key="`draft-part-pose-yaw-${formKey}`"
                :model-value="currentParticipant?.pose.yawDeg"
                type="number"
                size="small"
                aria-label="草稿参与者偏航角"
                @change="(v) => onParticipantPoseField('yaw', v)"
              />
            </div>
            <div v-if="fieldErrors['participant.pose.yaw']" class="field-error">{{ fieldErrors['participant.pose.yaw'] }}</div>
            <div class="section-title">速度 / 行为</div>
            <div class="prop-row">
              <span>速度（m/s）</span>
              <AwInput
                :key="`draft-part-speed-${formKey}`"
                :model-value="currentParticipant?.edit.speedMps"
                type="number"
                size="small"
                aria-label="草稿参与者速度"
                @change="onParticipantSpeed"
              />
            </div>
            <div v-if="fieldErrors['participant.speedMps']" class="field-error">{{ fieldErrors['participant.speedMps'] }}</div>
            <p class="note">速度上限：行人 3 m/s，自行车 10 m/s；超范围拒绝并恢复旧值。</p>
            <div class="prop-row">
              <span>行为</span>
              <AwSelect
                :model-value="currentParticipant?.edit.behavior"
                :options="participantBehaviorOptions"
                size="small"
                aria-label="草稿参与者行为"
                @change="onParticipantBehavior"
              />
            </div>
            <div v-if="fieldErrors['participant.behavior']" class="field-error">{{ fieldErrors['participant.behavior'] }}</div>
            <div class="section-title">轨迹（航点）</div>
            <div v-if="!currentParticipant || currentParticipant.edit.trajectory.length === 0" class="prop-row">
              <span>航点</span><b>无轨迹（静止）</b>
            </div>
            <div v-for="(wp, i) in currentParticipant?.edit.trajectory ?? []" :key="`draft-wp-${i}-${formKey}`" class="waypoint-row">
              <span class="waypoint-index">{{ i + 1 }}</span>
              <AwInput
                :model-value="wp.x"
                type="number"
                size="small"
                :aria-label="`航点 ${i + 1} X`"
                @change="(v) => onWaypointField(i, 'x', v)"
              />
              <AwInput
                :model-value="wp.y"
                type="number"
                size="small"
                :aria-label="`航点 ${i + 1} Y`"
                @change="(v) => onWaypointField(i, 'y', v)"
              />
              <AwButton size="small" text aria-label="航点上移" :disabled="i === 0" @click="onMoveWaypoint(i, -1)">↑</AwButton>
              <AwButton size="small" text aria-label="航点下移" :disabled="i === (currentParticipant?.edit.trajectory.length ?? 0) - 1" @click="onMoveWaypoint(i, 1)">↓</AwButton>
              <AwButton size="small" text aria-label="删除航点" @click="onRemoveWaypoint(i)">✕</AwButton>
            </div>
            <div v-if="fieldErrors['participant.trajectory']" class="field-error">{{ fieldErrors['participant.trajectory'] }}</div>
            <div class="prop-actions">
              <AwButton size="small" @click="onAddWaypoint">添加航点</AwButton>
            </div>
            <p class="note">轨迹预览折线显示在驾驶视口中（琥珀色）。空轨迹表示参与者静止。</p>
            <div class="section-title">触发条件</div>
            <div class="prop-row">
              <span>触发类型</span>
              <AwSelect
                :model-value="String(currentParticipant?.edit.trigger.type ?? 'none')"
                :options="triggerTypeOptions"
                size="small"
                aria-label="触发类型"
                @change="onParticipantTriggerType"
              />
            </div>
            <div v-if="currentParticipant?.edit.trigger.type === 'time'" class="prop-row">
              <span>启动时间（s）</span>
              <AwInput
                :key="`draft-part-trig-time-${formKey}`"
                :model-value="(currentParticipant.edit.trigger.atSeconds as number | undefined) ?? 0"
                type="number"
                size="small"
                aria-label="触发时间"
                @change="onParticipantTriggerTime"
              />
            </div>
            <div v-if="currentParticipant?.edit.trigger.type === 'distance'" class="prop-row">
              <span>触发距离（m）</span>
              <AwInput
                :key="`draft-part-trig-dist-${formKey}`"
                :model-value="(currentParticipant.edit.trigger.withinM as number | undefined) ?? 5"
                type="number"
                size="small"
                aria-label="触发距离"
                @change="onParticipantTriggerDistance"
              />
            </div>
            <div v-if="fieldErrors['participant.trigger']" class="field-error">{{ fieldErrors['participant.trigger'] }}</div>
            <p v-if="currentParticipant?.edit.trigger.type === 'manual'" class="note">手动触发在 P09 无触发动作，参与者将保持等待（见 A68）。</p>
            <p v-if="currentParticipant?.edit.trigger.type === 'distance'" class="note">距离触发：与自车的距离 ≤ 该值时启动。</p>
            <p class="note">事件触发（信号灯/碰撞）暂不支持——触发条件只有立即启动/时间/距离/手动四种。</p>
            <div class="section-title">终点行为</div>
            <div class="prop-row">
              <span>到达终点后</span>
              <AwSelect
                :model-value="currentParticipant?.edit.loop ? 'loop' : 'stop'"
                :options="loopOptions"
                size="small"
                aria-label="终点行为"
                @change="onParticipantLoop"
              />
            </div>
            <div class="prop-actions">
              <AwButton size="small" variant="danger" @click="onDeleteDraftParticipant">删除草稿参与者</AwButton>
            </div>
            <p class="note">草稿参与者未进实时运行，不出现在对象树与视口中；下次 Run 启动后生效。全部编辑走命令（可撤销）。</p>
          </template>

          <!-- 传感器属性（P11：挂载/参数/标定/故障/预览） -->
          <template v-else-if="selection.kind === 'sensor'">
            <template v-if="currentSensor">
              <div class="section-title">传感器 · {{ SENSOR_TYPE_LABELS[currentSensor.type] }}</div>
              <div class="prop-row"><span>状态</span><b>{{ sensorStatusText }}</b></div>
              <div class="prop-row"><span>数据来源</span><b>{{ sensorSourceText }}</b></div>
              <p v-if="!sensorSupported" class="field-error">当前引擎不支持该传感器（{{ sensorUnsupportedReason }}），参数已禁用，仅作记录。</p>
              <div class="section-title">挂载配置</div>
              <div class="prop-row">
                <span>挂载实体</span>
                <AwSelect
                  :model-value="currentSensor.mountEntityId"
                  :options="mountOptions"
                  :disabled="!sensorSupported"
                  size="small"
                  aria-label="挂载实体"
                  @change="onSensorMount"
                />
              </div>
              <div v-if="fieldErrors['sensor.mountEntityId']" class="field-error">{{ fieldErrors['sensor.mountEntityId'] }}</div>
              <div v-for="axis in (['x', 'y', 'z'] as const)" :key="`pos-${axis}`">
                <div class="prop-row">
                  <span>位置 {{ axis.toUpperCase() }}（m）</span>
                  <AwInput
                    :key="`sensor-pos-${axis}-${formKey}`"
                    :model-value="currentSensor.position?.[axis] ?? 0"
                    type="number"
                    size="small"
                    :disabled="!sensorSupported"
                    :aria-label="`挂载位置 ${axis.toUpperCase()}`"
                    @change="(v) => onSensorPosition(axis, v)"
                  />
                </div>
                <div v-if="fieldErrors[`sensor.position.${axis}`]" class="field-error">{{ fieldErrors[`sensor.position.${axis}`] }}</div>
              </div>
              <div v-for="axis in (['roll', 'pitch', 'yaw'] as const)" :key="`rot-${axis}`">
                <div class="prop-row">
                  <span>旋转 {{ axis }}（°）</span>
                  <AwInput
                    :key="`sensor-rot-${axis}-${formKey}`"
                    :model-value="currentSensor.rotation?.[axis] ?? 0"
                    type="number"
                    size="small"
                    :disabled="!sensorSupported"
                    :aria-label="`挂载旋转 ${axis}`"
                    @change="(v) => onSensorRotation(axis, v)"
                  />
                </div>
                <div v-if="fieldErrors[`sensor.rotation.${axis}`]" class="field-error">{{ fieldErrors[`sensor.rotation.${axis}`] }}</div>
              </div>
              <p class="note">挂载位置为相对挂载实体的局部坐标（x 前向、y 左向、z 向上）；挂在“场景固定点”时为世界坐标。挂载标记显示在驾驶视口中。</p>
              <div class="section-title">场景参数</div>
              <div v-for="spec in sensorSceneParams(currentSensor.type)" :key="spec.key">
                <div class="prop-row">
                  <span>{{ spec.label }}（{{ spec.unit }}）</span>
                  <AwInput
                    :key="`sensor-${spec.key}-${formKey}`"
                    :model-value="currentSensor[spec.key] ?? ''"
                    type="number"
                    size="small"
                    :disabled="!sensorSupported"
                    :aria-label="spec.label"
                    @change="(v) => onSensorSceneParam(spec.key, spec.label, v)"
                  />
                </div>
                <div v-if="fieldErrors[`sensor.${spec.key}`]" class="field-error">{{ fieldErrors[`sensor.${spec.key}`] }}</div>
              </div>
              <p class="note">场景参数随快照保存（P12）；范围 {{ sensorSceneParamRangeText }}。全部编辑走命令（可撤销）。</p>
              <div class="section-title">标定参数</div>
              <div v-for="spec in SENSOR_CALIBRATION_SPECS[currentSensor.type]" :key="spec.key">
                <div class="prop-row">
                  <span>{{ spec.label }}（{{ spec.unit }}）</span>
                  <AwInput
                    :key="`sensor-cal-${spec.key}-${formKey}`"
                    :model-value="(currentSensor.calibration?.[spec.key] as number | undefined) ?? ''"
                    type="number"
                    size="small"
                    :disabled="!sensorSupported"
                    :aria-label="spec.label"
                    @change="(v) => onSensorCalibration(spec.key, spec.label, v)"
                  />
                </div>
                <div v-if="fieldErrors[`sensor.calibration.${spec.key}`]" class="field-error">{{ fieldErrors[`sensor.calibration.${spec.key}`] }}</div>
              </div>
              <p class="note">标定参数：内参（Camera 焦距/主点）、外参（挂载位姿即外参）、时间同步（时间戳偏移 ms）。非法标定拒绝并提示。</p>
              <div class="section-title">引擎运行参数</div>
              <div v-for="spec in SENSOR_RUNTIME_PARAMS[currentSensor.type]" :key="spec.key">
                <div class="prop-row">
                  <span>{{ spec.label }}（{{ spec.unit }}）</span>
                  <AwInput
                    :key="`sensor-rt-${spec.key}-${formKey}`"
                    :model-value="(suiteConfig?.[currentSensor.type]?.[spec.key] as number | undefined) ?? ''"
                    type="number"
                    size="small"
                    :disabled="!sensorSupported || !suiteConfig"
                    :aria-label="spec.label"
                    @change="(v) => onSensorRuntimeParam(spec, v)"
                  />
                </div>
                <div v-if="fieldErrors[`sensor.runtime.${spec.key}`]" class="field-error">{{ fieldErrors[`sensor.runtime.${spec.key}`] }}</div>
              </div>
              <p class="note">引擎运行参数立即下发到后端传感器套件（内存态，不进快照、不进命令栈、不随场景保存）。</p>
              <div class="section-title">故障注入</div>
              <div class="prop-row">
                <span>故障模式</span>
                <AwSelect
                  :model-value="sensorFault"
                  :options="faultOptions"
                  :disabled="!sensorSupported || !suiteConfig"
                  size="small"
                  aria-label="故障模式"
                  @change="onSensorFault"
                />
              </div>
              <p class="note">故障模式沿用 Phase 4：none 正常 / blocked 遮挡（无回波）/ failed 失效（无回波）。故障是运行态，不进快照。</p>
              <div class="section-title">
                传感器预览
                <AwButton size="small" text aria-label="刷新传感器预览" @click="loadSensorPreview">刷新</AwButton>
              </div>
              <div v-if="previewLoading">加载中…</div>
              <div v-else-if="previewError" class="field-error">{{ previewError }}</div>
              <div v-else-if="!sim.state || sim.state.status !== 'running'" class="note">未运行——启动 Run 后可刷新预览。</div>
              <div v-else-if="!sensorPreview">无数据</div>
              <template v-else-if="currentSensor.type === 'lidar'">
                <div class="prop-row"><span>最近一帧点数</span><b>{{ sensorPreview.lidar.points.length }} 点 · {{ sensorPreview.lidar.channels }} 线</b></div>
                <div class="prop-row"><span>状态</span><b>{{ sensorPreview.lidar.status }}</b></div>
                <div v-for="b in lidarHistogram" :key="b.label" class="prop-row"><span>{{ b.label }}</span><b>{{ b.count }} 点</b></div>
              </template>
              <template v-else-if="currentSensor.type === 'camera'">
                <div class="prop-row"><span>状态</span><b>{{ sensorPreview.camera.status }}</b></div>
                <div v-if="sensorPreview.camera.detections.length === 0" class="note">视场内无目标</div>
                <div v-for="d in sensorPreview.camera.detections.slice(0, 10)" :key="d.actorId" class="prop-row">
                  <span>{{ d.actorId }}</span><b>{{ d.range.toFixed(1) }} m · {{ d.bearingDeg.toFixed(1) }}°</b>
                </div>
              </template>
              <template v-else-if="currentSensor.type === 'radar'">
                <div class="prop-row"><span>状态</span><b>{{ sensorPreview.radar.status }}</b></div>
                <div v-if="sensorPreview.radar.detections.length === 0" class="note">视场内无目标</div>
                <div v-for="d in sensorPreview.radar.detections.slice(0, 10)" :key="d.actorId" class="prop-row">
                  <span>{{ d.actorId }}</span><b>{{ d.range.toFixed(1) }} m · {{ d.bearingDeg.toFixed(1) }}° · {{ d.radialVelocity.toFixed(1) }} m/s</b>
                </div>
              </template>
              <template v-else-if="currentSensor.type === 'gnss'">
                <div class="prop-row"><span>状态</span><b>{{ sensorPreview.gnss.status }}</b></div>
                <div v-if="sensorPreview.gnss.position" class="prop-row"><span>定位</span><b>{{ sensorPreview.gnss.position.x.toFixed(2) }}，{{ sensorPreview.gnss.position.y.toFixed(2) }}</b></div>
                <div class="prop-row"><span>真值</span><b>{{ sensorPreview.gnss.positionTruth.x.toFixed(2) }}，{{ sensorPreview.gnss.positionTruth.y.toFixed(2) }}</b></div>
              </template>
              <template v-else-if="currentSensor.type === 'imu'">
                <div class="prop-row"><span>状态</span><b>{{ sensorPreview.imu.status }}</b></div>
                <div v-if="sensorPreview.imu.accel" class="prop-row"><span>加速度 x / y</span><b>{{ sensorPreview.imu.accel.x.toFixed(2) }} / {{ sensorPreview.imu.accel.y.toFixed(2) }} m/s²</b></div>
                <div v-if="sensorPreview.imu.gyro" class="prop-row"><span>角速度 z</span><b>{{ sensorPreview.imu.gyro.z.toFixed(2) }} °/s</b></div>
                <div class="prop-row"><span>真值加速度 x / y</span><b>{{ sensorPreview.imu.accelTruth.x.toFixed(2) }} / {{ sensorPreview.imu.accelTruth.y.toFixed(2) }} m/s²</b></div>
              </template>
              <template v-else-if="currentSensor.type === 'ultrasonic'">
                <div class="prop-row"><span>状态</span><b>{{ sensorPreview.ultrasonic.status }}</b></div>
                <div v-if="sensorPreview.ultrasonic.distance !== null" class="prop-row"><span>最近距离</span><b>{{ sensorPreview.ultrasonic.distance.toFixed(2) }} m · {{ sensorPreview.ultrasonic.actorId }}</b></div>
                <div v-else class="note">量程内无目标</div>
              </template>
              <p class="note">预览来自真实后端接口（/api/v1/precision/sensors/scan），基于当前运行位姿；无数据时明确显示“无数据”，不编造读数。</p>
              <div class="section-title">引擎能力</div>
              <table class="capability-table">
                <thead><tr><th>能力</th><th>Demo</th><th>CARLA</th><th>说明</th></tr></thead>
                <tbody>
                  <tr v-if="sensorCapabilityRow">
                    <td>{{ SENSOR_TYPE_LABELS[sensorCapabilityRow.type] }}</td>
                    <td><span :class="`cap-${sensorCapabilityRow.demo}`">{{ CAPABILITY_LEVEL_LABELS[sensorCapabilityRow.demo] }}</span></td>
                    <td><span :class="`cap-${sensorCapabilityRow.carla}`">{{ CAPABILITY_LEVEL_LABELS[sensorCapabilityRow.carla] }}</span></td>
                    <td class="cap-note">{{ sensorCapabilityRow.note }}</td>
                  </tr>
                </tbody>
              </table>
              <div v-if="currentSensor.id.startsWith('draft-sensor-')" class="prop-actions">
                <AwButton size="small" variant="danger" @click="onDeleteDraftSensor">删除草稿传感器</AwButton>
              </div>
              <p class="note">全部场景编辑走命令（可撤销）；引擎运行参数与故障注入是运行态，不进命令栈。</p>
            </template>
            <template v-else>
              <div class="section-title">传感器</div>
              <p class="note">找不到该传感器（可能已被删除）。</p>
            </template>
          </template>

          <!-- 事件属性 -->
          <template v-else-if="selection.kind === 'event' && selection.event">
            <div class="section-title">事件</div>
            <div class="prop-row"><span>时间</span><b>{{ selection.event.time.toFixed(1) }}s · 帧 {{ selection.event.frame }}</b></div>
            <div class="prop-row"><span>类型</span><b>{{ selection.event.type }}</b></div>
            <div class="prop-row"><span>消息</span><b>{{ selection.event.message }}</b></div>
          </template>

          <!-- 交通灯属性 -->
          <template v-else-if="selection.kind === 'traffic-light'">
            <div class="section-title">交通灯</div>
            <div class="prop-row"><span>相位</span><b>{{ sim.state?.trafficLight.phase ?? '—' }}</b></div>
            <div class="prop-row"><span>相位内时间</span><b>{{ sim.state?.trafficLight.timeInPhase.toFixed(1) ?? '—' }}s</b></div>
          </template>

          <!-- 路线属性 -->
          <template v-else-if="selection.kind === 'route'">
            <div class="section-title">路线</div>
            <div class="prop-row"><span>Demo 环线</span><b>{{ sim.routeSet ? '已设置' : '未设置' }}</b></div>
            <p class="note">Demo 环线是自车的固定环路，不可编辑；行人/自行车的轨迹在各自的参与者属性中编辑（航点列表）。</p>
          </template>

          <template v-else>
            <AwEmpty description="未连接引擎，暂无属性" />
          </template>
        </div>
      </template>
      <template #control>
        <ControlPanel
          :autoware-on="sim.autowareOn"
          :mode="sim.controlMode"
          :route-set="sim.routeSet"
          :motion="sim.motion"
          :emergency="sim.emergency"
          :velocity-limit="sim.velocityLimit"
          :algorithm-name="sim.state?.algorithm.name ?? '—'"
          :algorithm-status="sim.state?.algorithm.status ?? '—'"
          :sensors="sim.state?.sensors ?? { camera: '—', lidar: '—', radar: '—' }"
          @toggle-autoware="sim.autowareOn = !sim.autowareOn"
          @set-mode="onControlMode"
          @set-route="sim.setRoute()"
          @set-velocity-limit="sim.setVelocityLimit"
          @request-emergency="onRequestEmergency"
          @clear-emergency="sim.clearEmergency()"
        />
      </template>
    </AwTabs>
  </AwPanel>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  AwButton,
  AwEmpty,
  AwInput,
  AwPanel,
  AwSelect,
  AwSlider,
  AwTabs,
  confirmDialog,
  toast,
} from '../../../shared/components'
import type { OptionItem, TabItem } from '../../../shared/components'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore } from '../stores/workstation'
import { api } from '../../../api'
import type { SensorScanResult } from '../../../api'
import {
  CAPABILITY_LEVEL_LABELS,
  DYNAMICS_RANGES,
  ENVIRONMENT_CAPABILITY,
  LIGHTING_LABELS,
  LIGHTINGS,
  PARTICIPANT_BEHAVIORS,
  ROAD_STATE_LABELS,
  ROAD_STATES,
  SENSOR_CALIBRATION_SPECS,
  SENSOR_CAPABILITY,
  SENSOR_MOUNT_SCENE_ID,
  SENSOR_RUNTIME_PARAMS,
  SENSOR_TYPES,
  SENSOR_TYPE_LABELS,
  TIME_OF_DAY_LABELS,
  TIMES_OF_DAY,
  WEATHER_LABELS,
  WEATHERS,
  environmentCrossWarnings,
  modelsForParticipantKind,
  modelsForRole,
  participantModelInfo,
  sensorSceneParams,
  validateDynamicsParams,
  validateEnvironmentPatch,
  validateParticipantSpeed,
  validateParticipantTrigger,
  validateTrajectory,
  validateVehiclePose,
  vehicleModelInfo,
} from '../../simulation/models/scene'
import type { DynamicsParams, EnvironmentDraft, ParticipantEntity, SensorDraftEdit, SensorEntity, SensorRuntimeParamSpec, VehicleModelInfo } from '../../simulation/models/scene'
import ControlPanel from './ControlPanel.vue'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const tab = ref('props')
const tabs: TabItem[] = [
  { name: 'props', label: '属性' },
  { name: 'control', label: '车辆控制' },
]

const weatherOptions: OptionItem[] = WEATHERS.map((w) => ({ label: WEATHER_LABELS[w] ?? w, value: w }))
const timeOptions: OptionItem[] = TIMES_OF_DAY.map((t) => ({ label: TIME_OF_DAY_LABELS[t] ?? t, value: t }))
/** P10：光照/道路状态选项（中文标签）。 */
const lightingOptions: OptionItem[] = LIGHTINGS.map((l) => ({ label: LIGHTING_LABELS[l] ?? l, value: l }))
const roadStateOptions: OptionItem[] = ROAD_STATES.map((r) => ({ label: ROAD_STATE_LABELS[r] ?? r, value: r }))
/** P10：能力映射表折叠（默认展开）。 */
const capabilityOpen = ref(true)
/** P10：环境交叉提示（结冰/积雪路面的附着系数建议，只提示、不强制）。 */
const envWarnings = computed(() => environmentCrossWarnings(sim.env))
const controlOptions: OptionItem[] = [
  { label: 'Autonomous', value: 'Autonomous' },
  { label: 'Local', value: 'Local' },
  { label: 'Remote', value: 'Remote' },
  { label: 'Stop', value: 'Stop' },
]

type Selection =
  | { kind: 'scene' }
  | { kind: 'ego' }
  | { kind: 'npc'; npc: NonNullable<ReturnType<typeof findNpc>> }
  | { kind: 'npc-draft'; vehicle: ParticipantEntity }
  | { kind: 'participant'; participant: NonNullable<ReturnType<typeof findParticipant>> }
  | { kind: 'participant-draft'; participant: ParticipantEntity }
  | { kind: 'sensor'; sensor: SensorEntity }
  | { kind: 'event'; event: NonNullable<ReturnType<typeof findEvent>> }
  | { kind: 'traffic-light' }
  | { kind: 'route' }
  | { kind: 'none' }

function findNpc() {
  const id = ws.selectedNodeId
  if (!id?.startsWith('npc-')) return null
  return sim.state?.npcs.find((n) => n.id === id.slice(4)) ?? null
}
/** P09：按树节点 id 找实时参与者（节点 id ped-<id> / bike-<id>）。 */
function findParticipant() {
  const id = ws.selectedNodeId
  if (id?.startsWith('ped-')) return sim.state?.participants?.find((p) => p.id === id.slice(4)) ?? null
  if (id?.startsWith('bike-')) return sim.state?.participants?.find((p) => p.id === id.slice(5)) ?? null
  return null
}
function findEvent() {
  const id = ws.selectedNodeId
  if (!id?.startsWith('event-')) return null
  return sim.state?.events.find((e) => String(e.id) === id.slice(6)) ?? null
}

const selection = computed<Selection>(() => {
  const id = ws.selectedNodeId
  if (!sim.state) return { kind: 'none' }
  if (id === 'ego') return { kind: 'ego' }
  if (id?.startsWith('npc-')) {
    const npc = findNpc()
    return npc ? { kind: 'npc', npc } : { kind: 'scene' }
  }
  if (id?.startsWith('draft-npc-')) {
    const vehicle = ws.getDraftVehicle(id)
    return vehicle ? { kind: 'npc-draft', vehicle } : { kind: 'scene' }
  }
  // P09：实时参与者 / 草稿参与者。
  if (id?.startsWith('ped-') || id?.startsWith('bike-')) {
    const participant = findParticipant()
    return participant ? { kind: 'participant', participant } : { kind: 'scene' }
  }
  if (id?.startsWith('draft-ped-') || id?.startsWith('draft-bike-')) {
    const participant = ws.getDraftParticipant(id)
    return participant ? { kind: 'participant-draft', participant } : { kind: 'scene' }
  }
  if (id?.startsWith('sensor-') || id?.startsWith('draft-sensor-')) {
    const sensor = ws.sensorEntityForNode(id)
    return sensor ? { kind: 'sensor', sensor } : { kind: 'scene' }
  }
  if (id?.startsWith('event-')) {
    const event = findEvent()
    return event ? { kind: 'event', event } : { kind: 'scene' }
  }
  if (id?.startsWith('tl-')) return { kind: 'traffic-light' }
  if (id === 'route-demo') return { kind: 'route' }
  return { kind: 'scene' }
})

/** 选中参与者的实体 id（实时 ped-/bike- 节点；草稿节点不在此列）。 */
const selectedParticipantId = computed(() => {
  const id = ws.selectedNodeId
  if (!id) return null
  if (id.startsWith('ped-')) return id.slice(4)
  if (id.startsWith('bike-')) return id.slice(5)
  return null
})
const isHidden = computed(() => {
  const id = ws.selectedNodeId
  if (id?.startsWith('npc-')) return ws.hiddenNpcIds.has(id.slice(4))
  const pid = selectedParticipantId.value
  return pid ? ws.hiddenNpcIds.has(pid) : false
})
const isLocked = computed(() => {
  const id = ws.selectedNodeId
  if (id?.startsWith('npc-')) return ws.lockedIds.has(id.slice(4))
  const pid = selectedParticipantId.value
  return pid ? ws.lockedIds.has(pid) : false
})

// ---- P11：传感器编辑（挂载/参数/标定/故障/预览） ----
/** 当前选中传感器（有效视图；未选中时 null）。 */
const currentSensor = computed(() => {
  const sel = selection.value
  return sel.kind === 'sensor' ? sel.sensor : null
})
/** 传感器列表（场景分支显示；有效套件）。 */
const sensorList = computed(() => ws.sensorSuite())
/** 添加传感器类型（默认 IMU——默认套件没有，演示新增流程）。 */
const addSensorType = ref<SensorEntity['type']>('imu')
const addSensorTypeOptions: OptionItem[] = (SENSOR_TYPES as readonly string[]).map((t) => ({
  label: SENSOR_TYPE_LABELS[t as SensorEntity['type']] ?? t,
  value: t,
}))
/** 挂载实体选项（自车 / NPC / 参与者 / 场景固定点）。 */
const mountOptions = computed<OptionItem[]>(() => {
  const opts: OptionItem[] = [{ label: '自车（ego）', value: 'ego' }]
  for (const n of sim.state?.npcs ?? []) opts.push({ label: `交通车辆 ${n.id}`, value: n.id })
  for (const p of sim.state?.participants ?? []) opts.push({ label: `参与者 ${p.id}`, value: p.id })
  opts.push({ label: '场景固定点', value: SENSOR_MOUNT_SCENE_ID })
  return opts
})
/** 后端传感器运行配置（故障/运行参数的当前值；未加载时 null）。 */
const suiteConfig = ref<Record<string, Record<string, unknown>> | null>(null)
/** 传感器预览（最近一次 /precision/sensors/scan 结果）。 */
const sensorPreview = ref<SensorScanResult | null>(null)
const previewLoading = ref(false)
const previewError = ref('')

const sensorSupported = computed(() => {
  const s = currentSensor.value
  if (!s) return false
  if (s.supported === false) return false
  if (!sim.isCarla) return true
  const row = SENSOR_CAPABILITY.find((r) => r.type === s.type)
  return row?.carla !== 'unsupported'
})
const sensorUnsupportedReason = computed(() => {
  const s = currentSensor.value
  if (!s) return ''
  if (s.supported === false) return '该传感器在场景中标记为不支持'
  return SENSOR_CAPABILITY.find((r) => r.type === s.type)?.note ?? ''
})
const sensorStatusText = computed(() => {
  const s = currentSensor.value
  if (!s) return '—'
  if (!sensorSupported.value) return '不支持'
  if (s.type === 'camera') return sim.state?.sensors.camera ?? '—'
  if (s.type === 'lidar') return sim.state?.sensors.lidar ?? '—'
  if (s.type === 'radar') return sim.state?.sensors.radar ?? '—'
  return 'ok'
})
const sensorSourceText = computed(() => {
  const s = currentSensor.value
  if (!s) return '—'
  if (sim.isCarla) return s.type === 'imu' || s.type === 'ultrasonic' ? 'CARLA 未挂载' : 'CARLA 真实传感器'
  return 'Demo 模拟数据'
})
const sensorFault = computed(() => {
  const s = currentSensor.value
  if (!s) return 'none'
  return (suiteConfig.value?.[s.type]?.fault as string | undefined) ?? 'none'
})
const faultOptions: OptionItem[] = [
  { label: '正常（none）', value: 'none' },
  { label: '遮挡（blocked）', value: 'blocked' },
  { label: '失效（failed）', value: 'failed' },
]
/** 当前选中传感器的能力行（能力表只显示当前类型一行）。 */
const sensorCapabilityRow = computed(() => {
  const s = currentSensor.value
  if (!s) return null
  return SENSOR_CAPABILITY.find((r) => r.type === s.type) ?? null
})
/** 场景参数范围说明（面板提示用）。 */
const sensorSceneParamRangeText = computed(() => {
  const s = currentSensor.value
  if (!s) return ''
  return sensorSceneParams(s.type).map((spec) => `${spec.label} ${spec.min}..${spec.max}${spec.unit}`).join('；')
})
/** LiDAR 量程直方图（预览点按量程分桶）。 */
const lidarHistogram = computed(() => {
  const pts = sensorPreview.value?.lidar.points ?? []
  const buckets = [
    { label: '0–10 m', min: 0, max: 10, count: 0 },
    { label: '10–20 m', min: 10, max: 20, count: 0 },
    { label: '20–40 m', min: 20, max: 40, count: 0 },
    { label: '40–80 m', min: 40, max: 80, count: 0 },
    { label: '80 m 以上', min: 80, max: Infinity, count: 0 },
  ]
  for (const p of pts) {
    const b = buckets.find((x) => p.range >= x.min && p.range < x.max)
    if (b) b.count += 1
  }
  return buckets
})

async function loadSensorConfig() {
  try {
    const data = await api.getSensorConfig()
    if (data?.config) suiteConfig.value = data.config
  } catch { /* 配置加载失败时运行参数区显示空值，不阻塞面板 */ }
}
async function loadSensorPreview() {
  if (!sim.state || sim.state.status !== 'running') {
    sensorPreview.value = null
    previewError.value = ''
    return
  }
  previewLoading.value = true
  previewError.value = ''
  try {
    const data = await api.scanSensors({})
    sensorPreview.value = data ?? null
    if (!data) previewError.value = '无数据'
  } catch (e) {
    sensorPreview.value = null
    previewError.value = `无数据（${e instanceof Error ? e.message : '接口失败'}）`
  } finally {
    previewLoading.value = false
  }
}
watch(() => currentSensor.value?.id, (id) => {
  if (!id) return
  void loadSensorConfig()
  if (sim.state?.status === 'running') void loadSensorPreview()
}, { immediate: true })
/** 视口注册完成后补推挂载标记（store 的 refresh 在视口为空时跳过）。 */
watch(() => sim.driverView, (v) => {
  if (v) ws.refreshSensorMountMarkers()
})

function onSelectSensor(sensor: SensorEntity) {
  ws.selectNodeById(ws.draftAddedSensors.has(sensor.id) ? sensor.id : `sensor-${sensor.type}`)
}
function onAddSensor() {
  const sensor = ws.addDraftSensor(addSensorType.value)
  ws.selectNodeById(sensor.id)
}
function onDeleteDraftSensor() {
  const s = currentSensor.value
  if (!s) return
  if (ws.removeDraftSensor(s.id)) ws.selectNodeById(null)
}
function onSensorMount(value: string | number | null) {
  const s = currentSensor.value
  if (!s || typeof value !== 'string') return
  const res = ws.applySensorEdit(s.id, { mountEntityId: value }, `传感器挂载到 ${value === 'ego' ? '自车' : value}`)
  if (!res.ok) {
    fieldErrors.value = { 'sensor.mountEntityId': res.error ?? '挂载失败' }
    formKey.value += 1
  } else fieldErrors.value = {}
}
function onSensorPosition(axis: 'x' | 'y' | 'z', value: string | number) {
  const s = currentSensor.value
  if (!s) return
  const n = parseNumber(value, `sensor.position.${axis}`)
  if (n === null) return
  const res = ws.applySensorEdit(s.id, { position: { [axis]: n } }, `设置挂载位置 ${axis.toUpperCase()}`)
  if (!res.ok) {
    fieldErrors.value = { [`sensor.position.${axis}`]: res.error ?? '设置失败' }
    formKey.value += 1
  } else fieldErrors.value = {}
}
function onSensorRotation(axis: 'roll' | 'pitch' | 'yaw', value: string | number) {
  const s = currentSensor.value
  if (!s) return
  const n = parseNumber(value, `sensor.rotation.${axis}`)
  if (n === null) return
  const res = ws.applySensorEdit(s.id, { rotation: { [axis]: n } }, `设置挂载旋转 ${axis}`)
  if (!res.ok) {
    fieldErrors.value = { [`sensor.rotation.${axis}`]: res.error ?? '设置失败' }
    formKey.value += 1
  } else fieldErrors.value = {}
}
function onSensorSceneParam(key: 'frequencyHz' | 'fovDeg' | 'rangeM' | 'noiseSigma', label: string, value: string | number) {
  const s = currentSensor.value
  if (!s) return
  const n = parseNumber(value, `sensor.${key}`)
  if (n === null) return
  const res = ws.applySensorEdit(s.id, { [key]: n } as SensorDraftEdit, `设置${label}`)
  if (!res.ok) {
    fieldErrors.value = { [`sensor.${key}`]: res.error ?? '设置失败' }
    formKey.value += 1
  } else fieldErrors.value = {}
}
function onSensorCalibration(key: string, label: string, value: string | number) {
  const s = currentSensor.value
  if (!s) return
  const n = parseNumber(value, `sensor.calibration.${key}`)
  if (n === null) return
  const res = ws.applySensorEdit(s.id, { calibration: { [key]: n } }, `设置标定 ${label}`)
  if (!res.ok) {
    fieldErrors.value = { [`sensor.calibration.${key}`]: res.error ?? '设置失败' }
    formKey.value += 1
  } else fieldErrors.value = {}
}
async function onSensorRuntimeParam(spec: SensorRuntimeParamSpec, value: string | number) {
  const s = currentSensor.value
  if (!s) return
  const n = parseNumber(value, `sensor.runtime.${spec.key}`)
  if (n === null) return
  if (spec.integer && !Number.isInteger(n)) {
    fieldErrors.value = { [`sensor.runtime.${spec.key}`]: '请输入整数' }
    formKey.value += 1
    return
  }
  if (n < spec.min || n > spec.max) {
    fieldErrors.value = { [`sensor.runtime.${spec.key}`]: `取值范围 ${spec.min}..${spec.max}` }
    formKey.value += 1
    return
  }
  try {
    const data = await api.setSensorConfig({ [s.type]: { [spec.key]: n } })
    if (data?.config) suiteConfig.value = data.config
    fieldErrors.value = {}
  } catch (e) {
    toast.show({ message: e instanceof Error ? e.message : '下发失败', type: 'error' })
    formKey.value += 1
  }
}
async function onSensorFault(value: string | number | null) {
  const s = currentSensor.value
  if (!s || typeof value !== 'string') return
  try {
    const data = await api.setSensorConfig({ [s.type]: { fault: value } })
    if (data?.config) suiteConfig.value = data.config
  } catch (e) {
    toast.show({ message: e instanceof Error ? e.message : '故障注入失败', type: 'error' })
  }
}

// ---- P08：车辆编辑（模型/位姿/动力学/行为/路线；全部走命令，可撤销） ----
/** 字段级错误（key：'pose.x' / 'dynamics.massKg' / 'model' / 'behavior' / 'route' / 'add-model'）。 */
const fieldErrors = ref<Record<string, string>>({})
/** 表单 key：提交被拒时 +1，强制输入框恢复旧值。 */
const formKey = ref(0)
/** 动力学参数分组折叠（默认展开）。 */
const dynamicsOpen = ref(true)

const behaviorLabels: Record<string, string> = {
  cruise: '巡航',
  follow: '跟驰',
  stop: '停车',
  parked: '停放',
  crossing: '穿行',
  idle: '待命',
  yield: '让行',
}
const behaviorOptions: OptionItem[] = PARTICIPANT_BEHAVIORS.map((b) => ({
  label: `${behaviorLabels[b] ?? b}（${b}）`,
  value: b,
}))
const routeOptions: OptionItem[] = [
  { label: '无', value: '' },
  { label: 'Demo 环线', value: 'route-demo' },
]
const dynamicsModelOptions: OptionItem[] = [
  { label: '运动学（kinematic，默认）', value: 'kinematic' },
  { label: '3-DOF 自行车模型（bicycle）', value: 'bicycle' },
]

/** 当前选中车辆的编辑视图（自车 / NPC / 草稿车辆；未选中车辆时 null）。 */
const currentVehicle = computed(() => {
  const sel = selection.value
  if (sel.kind === 'ego') {
    const edit = ws.vehicleEditFor('ego')
    if (!edit || !sim.state) return null
    const draftPose = ws.getDraftPose('ego')
    return {
      entityId: 'ego',
      role: 'ego' as const,
      isDraft: false,
      edit,
      modelInfo: vehicleModelInfo(edit.model) ?? null,
      pose: draftPose ?? { x: sim.state.ego.x, y: sim.state.ego.y, yawDeg: degNum(sim.state.ego.yaw) },
    }
  }
  if (sel.kind === 'npc') {
    const edit = ws.vehicleEditFor(sel.npc.id)
    if (!edit) return null
    const draftPose = ws.getDraftPose(sel.npc.id)
    return {
      entityId: sel.npc.id,
      role: 'traffic' as const,
      isDraft: false,
      edit,
      modelInfo: vehicleModelInfo(edit.model) ?? null,
      pose: draftPose ?? { x: sel.npc.x, y: sel.npc.y, yawDeg: degNum(sel.npc.yaw) },
      npc: sel.npc,
    }
  }
  if (sel.kind === 'npc-draft') {
    const edit = ws.vehicleEditFor(sel.vehicle.id)
    if (!edit) return null
    return {
      entityId: sel.vehicle.id,
      role: 'traffic' as const,
      isDraft: true,
      edit,
      modelInfo: vehicleModelInfo(edit.model) ?? null,
      pose: {
        x: sel.vehicle.pose.x,
        y: sel.vehicle.pose.y,
        yawDeg: sel.vehicle.pose.yaw ?? 0,
      },
      draft: sel.vehicle,
    }
  }
  return null
})

function degNum(rad: number): number {
  return (rad * 180) / Math.PI
}

/** 当前选中车辆可选的模型（角色 × 引擎过滤）。 */
const vehicleModelOptions = computed<OptionItem[]>(() => {
  const v = currentVehicle.value
  if (!v) return []
  return modelsForRole(v.role, sim.isCarla).map((m: VehicleModelInfo) => ({
    label: m.label,
    value: m.id,
  }))
})

/** 添加车辆：可选模型（交通车辆 × 当前引擎）。 */
const addModelOptions = computed<OptionItem[]>(() =>
  modelsForRole('traffic', sim.isCarla).map((m: VehicleModelInfo) => ({
    label: m.label,
    value: m.id,
  })),
)
const addModel = ref('')

const dynamicsFieldList = (Object.keys(DYNAMICS_RANGES) as Array<keyof typeof DYNAMICS_RANGES>).map(
  (key) => ({ key, ...DYNAMICS_RANGES[key] }),
)

/** 尺寸/座位显示：null = 无此概念，显示“—”。 */
function fmtDim(v: number | null, unit = ' m'): string {
  return v === null ? '—' : `${v}${unit}`
}

function parseNumber(value: string | number, field: string): number | null {
  const n = typeof value === 'number' ? value : Number(String(value).trim())
  if (value === '' || !Number.isFinite(n)) {
    fieldErrors.value[field] = '请输入数字'
    formKey.value += 1
    return null
  }
  return n
}

function reject(errors: Array<{ field: string; message: string }>) {
  fieldErrors.value = {}
  for (const e of errors) fieldErrors.value[e.field] = e.message
  formKey.value += 1
}

/** 位姿字段提交（X/Y/偏航）：实时车辆走 P07 executeMove，草稿车辆走 store。 */
function onPoseField(field: 'x' | 'y' | 'yaw', value: string | number) {
  const v = currentVehicle.value
  if (!v) return
  const n = parseNumber(value, `pose.${field}`)
  if (n === null) return
  const candidate = {
    x: field === 'x' ? n : v.pose.x,
    y: field === 'y' ? n : v.pose.y,
    yawDeg: field === 'yaw' ? n : v.pose.yawDeg,
  }
  const issues = validateVehiclePose(candidate.x, candidate.y, candidate.yawDeg)
  if (issues.length > 0) {
    reject(issues)
    return
  }
  fieldErrors.value = {}
  if (v.isDraft) {
    const res = ws.updateDraftVehiclePose(v.entityId, candidate)
    if (!res.ok) toast.show({ message: res.error ?? '位姿修改失败', type: 'error' })
  } else {
    const ok = ws.executeMove(v.entityId, candidate)
    if (!ok) toast.show({ message: `位置超出场景边界 ±100 m`, type: 'error' })
  }
}

/** 动力学字段提交（自车专用；空值 = 恢复默认值）。 */
function onDynamicsField(key: keyof typeof DYNAMICS_RANGES, value: string | number) {
  const v = currentVehicle.value
  if (!v || !v.edit.dynamics) return
  const label = DYNAMICS_RANGES[key].label
  if (value === '' || String(value).trim() === '') {
    // 清空 = 取消草稿覆盖，恢复默认值。
    const res = ws.applyVehicleEdit(
      v.entityId,
      { dynamics: { [key]: undefined } as DynamicsParams },
      `恢复${label}默认值`,
    )
    if (!res.ok) toast.show({ message: res.error ?? '恢复失败', type: 'error' })
    else fieldErrors.value = {}
    return
  }
  const n = parseNumber(value, `dynamics.${key}`)
  if (n === null) return
  const candidate = { ...v.edit.dynamics, [key]: n }
  const issues = validateDynamicsParams(candidate, 'dynamics')
  if (issues.length > 0) {
    reject(issues)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyVehicleEdit(v.entityId, { dynamics: { [key]: n } as DynamicsParams }, `设置${label}`)
  if (!res.ok) {
    fieldErrors.value = { [`dynamics.${key}`]: res.error ?? '设置失败' }
    formKey.value += 1
  }
}

/** 动力学模型切换（自车；草稿，下次 Run 启动生效）。 */
function onDynamicsModel(value: string | number | null) {
  const v = currentVehicle.value
  if (!v || (value !== 'kinematic' && value !== 'bicycle')) return
  const res = ws.applyVehicleEdit(v.entityId, { dynamics: { dynamicsModel: value } }, '切换动力学模型')
  if (!res.ok) toast.show({ message: res.error ?? '切换失败', type: 'error' })
  else fieldErrors.value = {}
}

function onModel(value: string | number | null) {
  const v = currentVehicle.value
  if (!v || typeof value !== 'string') return
  const res = ws.applyVehicleEdit(v.entityId, { model: value }, '更换车辆模型')
  if (!res.ok) {
    fieldErrors.value = { model: res.error ?? '更换模型失败' }
    formKey.value += 1
  } else {
    fieldErrors.value = {}
  }
}

function onBehavior(value: string | number | null) {
  const v = currentVehicle.value
  if (!v || typeof value !== 'string') return
  const res = ws.applyVehicleEdit(v.entityId, { behavior: value }, '设置车辆行为')
  if (!res.ok) {
    fieldErrors.value = { behavior: res.error ?? '设置行为失败' }
    formKey.value += 1
  } else {
    fieldErrors.value = {}
  }
}

function onRoute(value: string | number | null) {
  const v = currentVehicle.value
  if (!v || typeof value !== 'string') return
  const res = ws.applyVehicleEdit(
    v.entityId,
    { routeId: value === '' ? null : value },
    '设置车辆路线',
  )
  if (!res.ok) {
    fieldErrors.value = { route: res.error ?? '设置路线失败' }
    formKey.value += 1
  } else {
    fieldErrors.value = {}
  }
}

/** 添加车辆（草稿交通车辆；对象树暂不显示，见 A64）。 */
function onAddVehicle() {
  if (!addModel.value) {
    fieldErrors.value = { 'add-model': '请先选择模型' }
    return
  }
  const res = ws.addDraftVehicle(addModel.value)
  if (!res.ok) {
    fieldErrors.value = { 'add-model': res.error ?? '添加失败' }
    toast.show({ message: res.error ?? '添加车辆失败', type: 'error' })
    return
  }
  fieldErrors.value = {}
  addModel.value = ''
  toast.show({ message: '已添加草稿车辆（未保存，保存后生效）', type: 'success' })
}

/** 删除实时 NPC（走 P06 删除确认流程，含关联对象）。 */
async function onDeleteNpc() {
  const v = currentVehicle.value
  if (!v || v.isDraft || v.role !== 'traffic') return
  const ok = await ws.deleteNodes(
    [{ id: `npc-${v.entityId}`, label: v.entityId, kind: 'npc', entityId: v.entityId }],
    'cat-npc',
  )
  if (ok) toast.show({ message: '已删除（草稿，保存后生效）', type: 'success' })
}

/** 删除草稿车辆（确认后从草稿移除）。 */
async function onDeleteDraftVehicle() {
  const v = currentVehicle.value
  if (!v || !v.isDraft) return
  const ok = await confirmDialog({
    title: '确认删除草稿车辆？',
    message: '该车辆尚未保存，删除后直接从工作草稿移除。',
    confirmText: '确认删除',
    type: 'warning',
  })
  if (!ok) return
  if (ws.removeDraftVehicle(v.entityId)) {
    toast.show({ message: '草稿车辆已删除', type: 'success' })
  }
}

// ---- P09：交通参与者编辑（行人/自行车；模型/位姿/速度/行为/轨迹/触发；全部走命令，可撤销） ----

/** 当前选中参与者的编辑视图（实时 / 草稿；未选中参与者时 null）。 */
const currentParticipant = computed(() => {
  const sel = selection.value
  if (sel.kind === 'participant') {
    const edit = ws.participantEditFor(sel.participant.id)
    if (!edit) return null
    const draftPose = ws.getDraftPose(sel.participant.id)
    return {
      entityId: sel.participant.id,
      kind: edit.kind,
      isDraft: false,
      edit,
      modelInfo: participantModelInfo(edit.model) ?? null,
      pose: draftPose ?? { x: sel.participant.x, y: sel.participant.y, yawDeg: sel.participant.yaw },
    }
  }
  if (sel.kind === 'participant-draft') {
    const edit = ws.participantEditFor(sel.participant.id)
    if (!edit) return null
    return {
      entityId: sel.participant.id,
      kind: edit.kind,
      isDraft: true,
      edit,
      modelInfo: participantModelInfo(edit.model) ?? null,
      pose: {
        x: sel.participant.pose.x,
        y: sel.participant.pose.y,
        yawDeg: sel.participant.pose.yaw ?? 0,
      },
    }
  }
  return null
})

/** 实时参与者状态文案（等待触发 / 运动中 / 已完成）。 */
function participantStatusLabel(p: { active: boolean; finished: boolean }): string {
  return p.finished ? '已完成' : p.active ? '运动中' : '等待触发'
}

/** 航点进度（当前航点 / 总数；轨迹未知时显示“—”）。 */
function participantProgress(p: { waypointIndex: number }): string {
  const total = currentParticipant.value?.edit.trajectory.length ?? 0
  if (total === 0) return '无轨迹'
  return `航点 ${Math.min(p.waypointIndex + 1, total)}/${total}`
}

/** 当前选中参与者可选的模型（按种类过滤）。 */
const participantModelOptions = computed<OptionItem[]>(() => {
  const p = currentParticipant.value
  if (!p) return []
  return modelsForParticipantKind(p.kind).map((m) => ({
    label: m.label,
    value: m.id,
  }))
})

/**
 * 按种类的行为选项（A48 行为集的子集；不支持的行为显示“（不支持）”并禁用）：
 * 行人特有 crossing；车辆特有 follow（参与者不可选）；自行车只有 cruise/stop/idle。
 */
const participantBehaviorOptions = computed<OptionItem[]>(() => {
  const kind = currentParticipant.value?.kind
  const supported: Record<string, string[]> = {
    pedestrian: ['crossing', 'stop', 'idle'],
    cyclist: ['cruise', 'stop', 'idle'],
  }
  const allowed = kind ? supported[kind] : []
  return PARTICIPANT_BEHAVIORS.map((b) => ({
    label: `${behaviorLabels[b] ?? b}（${b}）${allowed.includes(b) ? '' : '（不支持）'}`,
    value: b,
    disabled: !allowed.includes(b),
  }))
})

const triggerTypeOptions: OptionItem[] = [
  { label: '立即启动', value: 'none' },
  { label: '时间触发', value: 'time' },
  { label: '距离触发', value: 'distance' },
  { label: '手动触发', value: 'manual' },
]
const loopOptions: OptionItem[] = [
  { label: '停止', value: 'stop' },
  { label: '循环', value: 'loop' },
]

/** 添加参与者：类型 + 模型（类型切换时清空模型选择）。 */
const addParticipantKind = ref<'pedestrian' | 'cyclist'>('pedestrian')
const addParticipantKindOptions: OptionItem[] = [
  { label: '行人', value: 'pedestrian' },
  { label: '自行车', value: 'cyclist' },
]
const addParticipantModelOptions = computed<OptionItem[]>(() =>
  modelsForParticipantKind(addParticipantKind.value).map((m) => ({
    label: m.label,
    value: m.id,
  })),
)
const addParticipantModel = ref('')

/** 参与者编辑提交失败时：字段级提示 + 表单 key +1（输入框恢复旧值）。 */
function rejectParticipant(field: string, message: string) {
  fieldErrors.value = { [field]: message }
  formKey.value += 1
}

/** 参与者位姿字段提交（X/Y/偏航）：实时参与者走 P07 executeMove，草稿走 store。 */
function onParticipantPoseField(field: 'x' | 'y' | 'yaw', value: string | number) {
  const p = currentParticipant.value
  if (!p) return
  const n = parseNumber(value, `participant.pose.${field}`)
  if (n === null) return
  const candidate = {
    x: field === 'x' ? n : p.pose.x,
    y: field === 'y' ? n : p.pose.y,
    yawDeg: field === 'yaw' ? n : p.pose.yawDeg,
  }
  const issues = validateVehiclePose(candidate.x, candidate.y, candidate.yawDeg)
  if (issues.length > 0) {
    reject(issues.map((i) => ({ field: `participant.${i.field}`, message: i.message })))
    return
  }
  fieldErrors.value = {}
  if (p.isDraft) {
    const res = ws.updateDraftParticipantPose(p.entityId, candidate)
    if (!res.ok) toast.show({ message: res.error ?? '位姿修改失败', type: 'error' })
  } else {
    const ok = ws.executeMove(p.entityId, candidate)
    if (!ok) toast.show({ message: '位置超出场景边界 ±100 m', type: 'error' })
  }
}

/** 参与者速度提交（按种类限速；超范围拒绝并恢复旧值）。 */
function onParticipantSpeed(value: string | number) {
  const p = currentParticipant.value
  if (!p) return
  const n = parseNumber(value, 'participant.speedMps')
  if (n === null) return
  const err = validateParticipantSpeed(p.kind, n)
  if (err) {
    rejectParticipant('participant.speedMps', err)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyParticipantEdit(p.entityId, { speedMps: n }, '设置参与者速度')
  if (!res.ok) rejectParticipant('participant.speedMps', res.error ?? '设置速度失败')
}

/** 参与者模型切换。 */
function onParticipantModel(value: string | number | null) {
  const p = currentParticipant.value
  if (!p || typeof value !== 'string') return
  const res = ws.applyParticipantEdit(p.entityId, { model: value }, '更换参与者模型')
  if (!res.ok) rejectParticipant('participant.model', res.error ?? '更换模型失败')
  else fieldErrors.value = {}
}

/** 参与者行为切换。 */
function onParticipantBehavior(value: string | number | null) {
  const p = currentParticipant.value
  if (!p || typeof value !== 'string') return
  const res = ws.applyParticipantEdit(p.entityId, { behavior: value }, '设置参与者行为')
  if (!res.ok) rejectParticipant('participant.behavior', res.error ?? '设置行为失败')
  else fieldErrors.value = {}
}

/** 触发类型切换（切换时补齐该类型的默认参数）。 */
function onParticipantTriggerType(value: string | number | null) {
  const p = currentParticipant.value
  if (!p || typeof value !== 'string') return
  const prev = p.edit.trigger
  let trigger: Record<string, unknown>
  if (value === 'time') {
    trigger = { type: 'time', atSeconds: typeof prev.atSeconds === 'number' ? prev.atSeconds : 5 }
  } else if (value === 'distance') {
    trigger = {
      type: 'distance',
      withinM: typeof prev.withinM === 'number' ? prev.withinM : 5,
      entityId: 'ego',
    }
  } else {
    trigger = { type: value }
  }
  const err = validateParticipantTrigger(trigger)
  if (err) {
    rejectParticipant('participant.trigger', err)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyParticipantEdit(p.entityId, { trigger }, '设置触发条件')
  if (!res.ok) rejectParticipant('participant.trigger', res.error ?? '设置触发条件失败')
}

/** 时间触发参数提交（atSeconds ≥ 0）。 */
function onParticipantTriggerTime(value: string | number) {
  const p = currentParticipant.value
  if (!p) return
  const n = parseNumber(value, 'participant.trigger')
  if (n === null) return
  const trigger = { ...p.edit.trigger, atSeconds: n }
  const err = validateParticipantTrigger(trigger)
  if (err) {
    rejectParticipant('participant.trigger', err)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyParticipantEdit(p.entityId, { trigger }, '设置触发时间')
  if (!res.ok) rejectParticipant('participant.trigger', res.error ?? '设置触发时间失败')
}

/** 距离触发参数提交（withinM > 0）。 */
function onParticipantTriggerDistance(value: string | number) {
  const p = currentParticipant.value
  if (!p) return
  const n = parseNumber(value, 'participant.trigger')
  if (n === null) return
  const trigger = { ...p.edit.trigger, withinM: n }
  const err = validateParticipantTrigger(trigger)
  if (err) {
    rejectParticipant('participant.trigger', err)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyParticipantEdit(p.entityId, { trigger }, '设置触发距离')
  if (!res.ok) rejectParticipant('participant.trigger', res.error ?? '设置触发距离失败')
}

/** 终点行为切换（停止 / 循环）。 */
function onParticipantLoop(value: string | number | null) {
  const p = currentParticipant.value
  if (!p || (value !== 'stop' && value !== 'loop')) return
  const res = ws.applyParticipantEdit(p.entityId, { loop: value === 'loop' }, '设置终点行为')
  if (!res.ok) toast.show({ message: res.error ?? '设置失败', type: 'error' })
  else fieldErrors.value = {}
}

/** 航点 X/Y 字段提交（单点改动走命令；越界拒绝并恢复旧值）。 */
function onWaypointField(index: number, axis: 'x' | 'y', value: string | number) {
  const p = currentParticipant.value
  if (!p) return
  const n = parseNumber(value, 'participant.trajectory')
  if (n === null) return
  const trajectory = p.edit.trajectory.map((wp, i) =>
    i === index ? { ...wp, [axis]: n } : wp,
  )
  const issues = validateTrajectory(trajectory, 'trajectory')
  if (issues.length > 0) {
    rejectParticipant('participant.trajectory', issues[0].message)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyParticipantEdit(p.entityId, { trajectory }, `设置航点 ${index + 1}`)
  if (!res.ok) rejectParticipant('participant.trajectory', res.error ?? '设置航点失败')
}

/** 添加航点（追加在轨迹末尾）。 */
function onAddWaypoint() {
  const p = currentParticipant.value
  if (!p) return
  const res = ws.addParticipantWaypoint(p.entityId)
  if (!res.ok) toast.show({ message: res.error ?? '添加航点失败', type: 'error' })
}

/** 删除指定航点。 */
function onRemoveWaypoint(index: number) {
  const p = currentParticipant.value
  if (!p) return
  const res = ws.removeParticipantWaypoint(p.entityId, index)
  if (!res.ok) toast.show({ message: res.error ?? '删除航点失败', type: 'error' })
}

/** 上移/下移指定航点。 */
function onMoveWaypoint(index: number, direction: -1 | 1) {
  const p = currentParticipant.value
  if (!p) return
  const res = ws.moveParticipantWaypoint(p.entityId, index, direction)
  if (!res.ok) toast.show({ message: res.error ?? '移动航点失败', type: 'error' })
}

/** 添加参与者（草稿行人/自行车；对象树暂不显示，见 A64）。 */
function onAddParticipant() {
  if (!addParticipantModel.value) {
    fieldErrors.value = { 'add-participant': '请先选择模型' }
    return
  }
  const res = ws.addDraftParticipant(addParticipantKind.value, addParticipantModel.value)
  if (!res.ok) {
    fieldErrors.value = { 'add-participant': res.error ?? '添加失败' }
    toast.show({ message: res.error ?? '添加参与者失败', type: 'error' })
    return
  }
  fieldErrors.value = {}
  addParticipantModel.value = ''
  toast.show({ message: '已添加草稿参与者（未保存，下次 Run 启动后生效）', type: 'success' })
}

/** 删除实时参与者（走 P06 删除确认流程，含关联对象）。 */
async function onDeleteParticipant() {
  const p = currentParticipant.value
  if (!p || p.isDraft) return
  const prefix = p.kind === 'cyclist' ? 'bike' : 'ped'
  const catId = p.kind === 'cyclist' ? 'cat-bicycle' : 'cat-pedestrian'
  const ok = await ws.deleteNodes(
    [{ id: `${prefix}-${p.entityId}`, label: p.entityId, kind: p.kind === 'cyclist' ? 'bicycle' : 'pedestrian', entityId: p.entityId }],
    catId,
  )
  if (ok) toast.show({ message: '已删除（草稿，保存后生效）', type: 'success' })
}

/** 删除草稿参与者（确认后从草稿移除）。 */
async function onDeleteDraftParticipant() {
  const p = currentParticipant.value
  if (!p || !p.isDraft) return
  const ok = await confirmDialog({
    title: '确认删除草稿参与者？',
    message: '该参与者尚未保存，删除后直接从工作草稿移除。',
    confirmText: '确认删除',
    type: 'warning',
  })
  if (!ok) return
  if (ws.removeDraftParticipant(p.entityId)) {
    toast.show({ message: '草稿参与者已删除', type: 'success' })
  }
}

function onSceneName(value: string | number) {
  ws.setSceneName(String(value))
}
/** P10：环境下发（命令内调用；失败 toast 提示，命令仍保留，见 A78）。 */
async function dispatchEnv(patch: Partial<EnvironmentDraft>): Promise<void> {
  try {
    await sim.setEnv(patch)
  } catch (e) {
    toast.show({ message: `环境下发失败：${e instanceof Error ? e.message : String(e)}`, type: 'error' })
  }
}

/** P10：环境编辑提交（先本地校验，再走命令入栈；失败列出字段级错误并恢复输入）。 */
function submitEnv(patch: Partial<EnvironmentDraft>, label: string): void {
  const issues = validateEnvironmentPatch(patch)
  if (issues.length > 0) {
    reject(issues)
    return
  }
  fieldErrors.value = {}
  const res = ws.applyEnvironmentEdit(patch, dispatchEnv, label)
  if (!res.ok) {
    fieldErrors.value = { environment: res.error ?? '设置失败' }
    formKey.value += 1
  }
}

function onWeather(value: string | number | null) {
  if (typeof value !== 'string') return
  submitEnv({ weather: value }, `环境：天气改为${WEATHER_LABELS[value] ?? value}`)
}
function onLighting(value: string | number | null) {
  if (typeof value !== 'string') return
  submitEnv({ lighting: value }, `环境：光照改为${LIGHTING_LABELS[value] ?? value}`)
}
function onClockTime(value: string | number) {
  const v = String(value).trim()
  // 空值 = 清除时刻（时段不再由时刻派生）。
  if (v === '') {
    submitEnv({ clockTime: null }, '环境：清除时刻')
    return
  }
  submitEnv({ clockTime: v }, `环境：时刻改为 ${v}`)
}
function onFog(value: number) {
  submitEnv({ fog: value / 100 }, `环境：雾浓度改为 ${value}%`)
}
function onRain(value: number) {
  submitEnv({ rain: value / 100 }, `环境：雨强度改为 ${value}%`)
}
function onSnow(value: number) {
  submitEnv({ snow: value / 100 }, `环境：雪强度改为 ${value}%`)
}
function onRoadState(value: string | number | null) {
  if (typeof value !== 'string') return
  submitEnv({ roadState: value }, `环境：道路状态改为${ROAD_STATE_LABELS[value] ?? value}`)
}
function onFriction(value: number) {
  submitEnv({ friction: value }, `环境：摩擦系数改为 ${value.toFixed(2)}`)
}
function onTimeOfDay(value: string | number | null) {
  if (typeof value !== 'string') return
  submitEnv({ timeOfDay: value }, `环境：时段改为${TIME_OF_DAY_LABELS[value] ?? value}`)
}
function onControlMode(value: string | number | null) {
  if (typeof value === 'string') void sim.setControlMode(value)
}
function onToggleVisibility() {
  const id = ws.selectedNodeId
  if (id?.startsWith('npc-')) {
    const ok = ws.toggleNpcVisibility(id.slice(4))
    if (!ok) toast.show({ message: '该车辆已锁定，不可隐藏', type: 'warning' })
    return
  }
  // P09：参与者显隐（与 NPC 共用 hiddenNpcIds，按实体 id 索引）。
  const pid = selectedParticipantId.value
  if (pid) {
    const ok = ws.toggleNpcVisibility(pid)
    if (!ok) toast.show({ message: '该参与者已锁定，不可隐藏', type: 'warning' })
  }
}
function onLocate() {
  if (!ws.locateSelected()) toast.show({ message: '找不到该实体的位置', type: 'warning' })
}

async function onRequestEmergency() {
  const ok = await confirmDialog({
    title: '确认紧急停止？',
    message: '这会停止当前 Run（POST /engine/run/stop）并进入 MRM Active 状态。Demo 状态，非认证安全功能。',
    confirmText: '确认紧急停止',
    type: 'warning',
  })
  if (ok) void sim.confirmEmergency()
}
</script>

<style scoped>
.props-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.props-panel :deep(.aw-panel-body) {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}
.props-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  font-size: var(--aw-font-size-md);
  color: var(--aw-color-text-primary);
}
.section-title {
  font-size: 11px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--aw-color-text-secondary);
  border-bottom: 1px solid var(--aw-color-border);
  padding-bottom: 4px;
  margin-top: 4px;
}
.prop-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  min-height: 28px;
}
.prop-row > span:first-child {
  color: var(--aw-color-text-secondary);
  flex-shrink: 0;
}
.prop-row b {
  font-weight: 600;
  text-align: right;
}
.prop-actions {
  display: flex;
  gap: 6px;
}
.color-chip {
  display: inline-block;
  width: 20px;
  height: 20px;
  border-radius: 4px;
  border: 1px solid var(--aw-color-border);
}
.note {
  font-size: 11px;
  color: var(--aw-color-text-secondary);
  margin: 0;
  line-height: 1.4;
}
.field-error {
  font-size: 11px;
  color: var(--aw-color-danger);
  margin: -4px 0 0;
  line-height: 1.4;
}
/* P10：环境交叉提示（警告色）与引擎能力映射表。 */
.field-warning {
  font-size: 11px;
  color: var(--aw-color-warning);
  margin: -4px 0 0;
  line-height: 1.4;
}
/* P13：快照环境待生效提示（警告色）。 */
.pending-note {
  font-size: 11px;
  color: var(--aw-color-warning);
  margin: 0 0 4px;
  line-height: 1.4;
}
.capability-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 11px;
  color: var(--aw-color-text-primary);
}
.capability-table th,
.capability-table td {
  border-bottom: 1px solid var(--aw-color-border);
  padding: 4px 6px;
  text-align: left;
  vertical-align: top;
}
.capability-table th {
  color: var(--aw-color-text-secondary);
  font-weight: 600;
}
.cap-note {
  color: var(--aw-color-text-secondary);
  line-height: 1.4;
}
.cap-supported {
  color: var(--aw-color-success);
}
.cap-partial {
  color: var(--aw-color-warning);
}
.cap-unsupported {
  color: var(--aw-color-text-secondary);
}
/* P09：轨迹航点行（序号 + X/Y 输入 + 排序/删除按钮）。 */
.waypoint-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 28px;
}
.waypoint-index {
  color: var(--aw-color-text-secondary);
  flex-shrink: 0;
  width: 14px;
  text-align: right;
}
</style>
