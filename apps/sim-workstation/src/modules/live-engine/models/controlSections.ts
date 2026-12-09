export const controlSections = [
  { id: 'driving', label: '车辆运行控制' },
  { id: 'version', label: '引擎版本' },
  { id: 'braking', label: '制动算法' },
  { id: 'traffic', label: '交通流' },
  { id: 'pedestrians', label: '行人剧本' },
  { id: 'import', label: '场景导入' },
] as const
export type ControlSection = typeof controlSections[number]['id']
