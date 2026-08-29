/**
 * 输入防抖。
 *
 * 侧栏岗位关键词一旦改成服务端筛选，每敲一个字符就是一次 `/jobs` 请求；查询层
 * 只能去重「同 key 的并发请求」，救不了「每个字符一个新 key」。防抖必须发生在
 * 组成 key 之前，所以放在这里而不是查询层里。
 */

import { useEffect, useState } from 'react'

export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value)

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])

  return debounced
}
