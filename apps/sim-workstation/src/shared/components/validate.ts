/**
 * src/shared/components/validate.ts — P01 设计系统：非法 prop 值的统一处理。
 * 规则（总规格 §4 / 任务单异常处理）：非法值必须有默认值或控制台告警，
 * 不得静默错乱。Vue 自带的 prop validator 只在开发环境告警；
 * 本 helper 在运行期把非法值回落到安全值并告警，生产环境同样生效。
 */

/**
 * 枚举值校验：值在允许列表内则原样返回；否则告警并回落到 fallback。
 * value 为 undefined 时直接返回 fallback（与 withDefaults 的默认值语义一致）。
 */
export function fallbackIfInvalid<T extends string>(
  component: string,
  prop: string,
  value: T | undefined,
  allowed: readonly T[],
  fallback: T,
): T {
  if (value === undefined) return fallback
  if ((allowed as readonly string[]).includes(value)) return value
  console.warn(
    `[${component}] 非法 ${prop}="${String(value)}"，可用值：${allowed.join(' / ')}，已回落到 "${fallback}"。`,
  )
  return fallback
}
