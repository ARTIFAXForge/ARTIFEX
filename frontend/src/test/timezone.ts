// 多处单测把本地时间断言写死成「2026-08-27 10:41」这类字符串，隐含 UTC+8：
// 开发机（Asia/Shanghai）全绿，而 CI 的 ubuntu runner 是 TZ=UTC，同一套断言必红。
// 这里把测试进程的时区钉死；Node 在给 process.env.TZ 赋值时会重置 Date 的时区缓存，
// 所以放在 setupFiles 最前面即可对整个 worker 生效。
//
// 两份 vitest 配置（vitest.config.ts / vitest.coverage.config.ts 的 unit 与 components
// 项目）都引用本文件，避免只有其中一条命令在非 UTC+8 环境下通过。
process.env.TZ = 'Asia/Shanghai'
