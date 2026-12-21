import { describe, expect, it } from 'vitest'
import { parameters } from './benchParameters'
import type { ScenarioVersion } from '../../simulation/models/scene'

const version = (snapshot: unknown) => ({ snapshot } as ScenarioVersion)

describe('传感器环境参数中文名', () => {
  it('草稿传感器英文编号译为中文类型名，单位中文化', () => {
    const rows = parameters(version({ sensors: [
      { id: 'sensor-camera-ego', type: 'camera', frequencyHz: 20, fovDeg: 90, rangeM: 100, noiseSigma: 0.3 },
      { id: 'sensor-lidar-ego', type: 'lidar', frequencyHz: 10, rangeM: 80 },
    ] }), 'sensors')
    const labels = rows.map(row => row.label).join(' ')
    expect(labels).toContain('相机（第 1 路） · 帧率')
    expect(labels).toContain('激光雷达（第 1 路）')
    expect(labels).not.toContain('sensor-camera-ego')
    expect(rows.find(row => row.label.endsWith('帧率'))?.unit).toBe('帧/秒')
  })

  it('原生传感器英文类型译为中文', () => {
    const rows = parameters(version({
      schemaVersion: 'carla-native-bind-existing/1.0',
      nativeSensors: [{ kind: 'camera', sensorId: 3, attributes: { fov: 90, image_size_x: 1920 } }],
    }), 'sensors')
    expect(rows.map(row => row.label)).toEqual(['相机（第 1 路）· 视场角', '相机（第 1 路）· 图像宽度'])
    expect(rows[1].unit).toBe('像素')
    expect(rows[0]).toMatchObject({ sensorKind: 'camera', sensorKey: 'fovDeg', numeric: 90 })
  })

  it('原生传感器帧率由采样间隔换算且可编辑', () => {
    const rows = parameters(version({
      schemaVersion: 'carla-native-bind-existing/1.0',
      nativeSensors: [{ kind: 'radar', sensorId: 4,
        attributes: { sensor_tick: 0.1, horizontal_fov: 35, range: 100 } }],
    }), 'sensors')
    expect(rows.map(row => [row.sensorKey, row.numeric])).toEqual(
      [['frequencyHz', 10], ['rangeM', 100], ['fovDeg', 35]])
  })
})
