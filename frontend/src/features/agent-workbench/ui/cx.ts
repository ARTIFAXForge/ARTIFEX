/**
 * 类名拼接。上游用 `clsx`，本仓库没有这个依赖也装不了新依赖，
 * 所以给一个等价的最小实现（只支持这里真正用到的两种入参）。
 */
export function cx(
  ...values: (string | false | null | undefined)[]
): string {
  return values.filter(Boolean).join(' ')
}
