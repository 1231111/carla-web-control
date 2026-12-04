// Presentation only. Protocol values, source identifiers and objects stay raw.
export function displayEngineText(value) {
  return typeof value === 'string' ? value.replace(/carla/gi, '仿真引擎') : value;
}
