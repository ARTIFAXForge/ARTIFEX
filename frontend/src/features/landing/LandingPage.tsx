import { useEffect, useRef } from 'react'
import {
  ArrowDown,
  ArrowRight,
  BadgeCheck,
  ChevronRight,
  Database,
  FileSearch,
  LogIn,
  Network,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { getWorkspaceHref } from '../../components/navigation/workspaceLocation'
import { ShinyText } from '../../components/ui/ShinyText'

const heroVideoUrl =
  'https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260505_101331_74f9b798-3f00-4e86-8a01-377aa16ffeaa.mp4'

const slowRevealEase = [0.16, 1, 0.3, 1] as const

type ValuePillar = {
  title: string
  description: string
  icon: LucideIcon
}

type ProductStage = {
  eyebrow: string
  title: string
  description: string
  items: string[]
  icon: LucideIcon
}

const valuePillars: ValuePillar[] = [
  {
    title: '变化，不再靠猜',
    description:
      '汇聚多源岗位信息，持续识别岗位、技能与能力要求的真实变化',
    icon: FileSearch,
  },
  {
    title: '结论，回到证据',
    description:
      '保留来源、岗位原文与审核记录，让每一项能力都可以解释、可以复核',
    icon: ShieldCheck,
  },
  {
    title: '能力，可以连接',
    description:
      '用统一的能力语言连接岗位、人才与学习路径，为匹配和差距分析建立共同尺度',
    icon: Network,
  },
]

const productStages: ProductStage[] = [
  {
    eyebrow: 'DATA FOUNDATION',
    title: '可信数据底座',
    description: '先让来源、领域和使用范围清楚可控',
    items: ['数据源', '领域字典'],
    icon: Database,
  },
  {
    eyebrow: 'GOVERNANCE LOOP',
    title: '质量治理闭环',
    description: '在同一条链路中追踪进度、异常与审核',
    items: ['任务中心', '审核中心'],
    icon: BadgeCheck,
  },
  {
    eyebrow: 'CAPABILITY LAYER',
    title: '能力业务应用',
    description: '让可信数据继续支撑洞察、图谱与匹配',
    items: ['岗位洞察', '能力图谱', '人岗服务'],
    icon: Network,
  },
]

export function LandingPage() {
  const shouldReduceMotion = useReducedMotion()
  const videoRef = useRef<HTMLVideoElement>(null)

  useEffect(() => {
    const video = videoRef.current

    if (!video) {
      return
    }

    if (shouldReduceMotion) {
      video.pause()
      return
    }

    void video.play().catch(() => {
      // The static first frame remains a safe fallback when autoplay is blocked.
    })
  }, [shouldReduceMotion])

  const revealInitial = shouldReduceMotion
    ? false
    : { opacity: 0, y: 22 }
  const cardRevealInitial = shouldReduceMotion
    ? false
    : {
        opacity: 0,
        y: 64,
        scale: 0.94,
        filter: 'blur(10px)',
      }
  const cardRevealTarget = {
    opacity: 1,
    y: 0,
    scale: 1,
    filter: 'blur(0px)',
  }

  function getCardRevealTransition(delay = 0) {
    return {
      duration: shouldReduceMotion ? 0 : 0.88,
      delay: shouldReduceMotion ? 0 : delay,
      ease: slowRevealEase,
    }
  }

  return (
    <main className="min-h-screen overflow-x-hidden bg-[linear-gradient(180deg,#dce8ff_0%,#edf3ff_34%,#f5f7fb_70%,#fbfbfd_100%)] px-3 py-4 text-[#0a1b33] sm:px-5 md:px-8 md:py-8">
      <section
        className="relative mx-auto flex h-[680px] w-full max-w-[1400px] flex-col overflow-hidden rounded-[42px] border border-white/75 bg-white shadow-[0_38px_100px_-24px_rgba(45,76,142,0.3)] ring-1 ring-[#d4e0f8]/70 md:h-[720px] md:rounded-[48px] xl:h-[760px]"
        id="top"
        aria-labelledby="landing-heading"
      >
        <div className="absolute inset-0 z-0 select-none overflow-hidden pointer-events-none">
          <video
            ref={videoRef}
            className="h-full w-full scale-105 object-cover object-[58%_center] transition-transform duration-1000 md:object-center"
            src={heroVideoUrl}
            autoPlay={!shouldReduceMotion}
            loop
            muted
            playsInline
            preload="metadata"
            aria-hidden="true"
            tabIndex={-1}
          />
        </div>

        <motion.header
          className="relative z-20 flex items-center justify-between px-6 pt-6 md:px-12 md:pt-9"
          initial={shouldReduceMotion ? false : { opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
        >
          <a
            className="inline-flex items-center gap-3 rounded-full border border-white/70 bg-white/75 py-1.5 pl-1.5 pr-4 text-[#0a1b33] shadow-sm backdrop-blur-xl hover:text-[#0a1b33]"
            href="#top"
            aria-label="ARTIFEX 首页"
          >
            <span className="grid h-8 w-8 place-items-center rounded-full border border-slate-100 bg-white shadow-sm">
              <img className="h-5 w-5" src="/favicon.svg" alt="" />
            </span>
            <span className="font-display text-[13px] font-semibold tracking-[0.12em]">
              ARTIFEX
            </span>
          </a>

          <a
            className="inline-flex items-center gap-1.5 rounded-full border border-white/70 bg-white/80 px-4 py-2.5 text-[12px] font-semibold text-[#0a1b33] shadow-sm backdrop-blur-xl transition-colors hover:bg-white hover:text-[#0a1b33] md:px-5"
            href={getWorkspaceHref()}
          >
            工作台
            <ChevronRight aria-hidden="true" size={14} />
          </a>
        </motion.header>

        <div className="relative z-20 flex flex-1 items-center px-7 pb-20 md:px-16 md:pb-24">
          <motion.div
            className="flex max-w-[760px] flex-col items-start"
            initial={revealInitial}
            animate={{ opacity: 1, y: 0 }}
            transition={{
              duration: 0.72,
              delay: shouldReduceMotion ? 0 : 0.12,
              ease: [0.22, 1, 0.36, 1],
            }}
          >
            <p className="mb-5 rounded-full border border-white/70 bg-white/75 px-3 py-1.5 text-[10px] font-semibold tracking-[0.16em] text-[#52627a] shadow-sm backdrop-blur-xl">
              岗位能力图谱平台
            </p>
            <h1
              className="font-art text-[38px] font-normal leading-[1.06] tracking-[-0.04em] text-[#10233f] sm:text-[43px] md:text-[52px] xl:text-[56px]"
              id="landing-heading"
            >
              让每一项岗位能力，
              <br />
              都有证据可循
            </h1>
            <p className="mt-7 max-w-[610px] text-[14px] leading-7 text-slate-600 md:text-[16px]">
              ARTIFEX 把分散的岗位 JD
              转化为可追溯、可审核、可持续更新的能力数据，为岗位洞察、能力分析与人岗匹配建立可信基础
            </p>
            <div className="mt-9 flex flex-wrap items-center gap-4">
              <motion.a
                className="inline-flex items-center gap-2 rounded-full bg-[#0a152d] px-6 py-3.5 text-[13px] font-semibold text-white shadow-sm hover:text-white"
                href={getWorkspaceHref()}
                whileHover={
                  shouldReduceMotion ? undefined : { scale: 1.035 }
                }
                whileTap={
                  shouldReduceMotion ? undefined : { scale: 0.98 }
                }
                transition={{ type: 'spring', stiffness: 420, damping: 24 }}
              >
                进入工作台
                <ArrowRight aria-hidden="true" size={15} />
              </motion.a>
              <a
                className="inline-flex items-center gap-2 rounded-full px-2 py-3 text-[13px] font-semibold text-[#0a1b33] hover:text-[#6656cd]"
                href="#why-artifex"
              >
                了解 ARTIFEX
                <ArrowDown aria-hidden="true" size={14} />
              </a>
            </div>
          </motion.div>
        </div>

        <div className="relative z-20 flex items-center justify-between px-7 pb-7 text-[9px] font-semibold tracking-[0.14em] text-slate-500 md:px-12 md:pb-9">
          <span>JOB DATA → CAPABILITY EVIDENCE</span>
          <span className="hidden sm:inline">ARTIFEX / 2026</span>
        </div>
      </section>

      <section
        className="mx-auto w-full max-w-[1400px] scroll-mt-10 py-20 md:py-24"
        id="why-artifex"
        aria-labelledby="landing-value-heading"
      >
        <motion.header
          className="max-w-[760px]"
          initial={revealInitial}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.35 }}
          transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
        >
          <p className="mb-3 text-[10px] font-semibold tracking-[0.18em] text-[#6656cd]">
            WHY ARTIFEX
          </p>
          <h2
            className="font-art text-[30px] font-normal leading-[1.18] tracking-[-0.025em] text-[#10233f] md:text-[42px]"
            id="landing-value-heading"
          >
            从岗位语言，到可信决策
          </h2>
        </motion.header>

        <ol className="mt-14 grid gap-4 md:grid-cols-3">
          {valuePillars.map((pillar, index) => {
            const Icon = pillar.icon

            return (
              <motion.li
                className="group relative min-h-[270px] rounded-[30px] border border-[#dbe3f2] bg-white/88 p-7 shadow-[0_26px_68px_-38px_rgba(58,82,145,0.3)] backdrop-blur-sm transition-[border-color,box-shadow] duration-300 hover:border-[#c7c0f2] hover:shadow-[0_32px_76px_-38px_rgba(91,78,181,0.34)] md:p-8"
                initial={cardRevealInitial}
                whileInView={cardRevealTarget}
                viewport={{
                  once: true,
                  amount: 0.22,
                  margin: '0px 0px -8% 0px',
                }}
                transition={getCardRevealTransition(index * 0.12)}
                key={pillar.title}
              >
                <div className="flex items-center justify-between">
                  <span className="grid h-11 w-11 place-items-center rounded-2xl bg-[#f0edff] text-[#6656cd] transition-colors group-hover:bg-[#6656cd] group-hover:text-white">
                    <Icon aria-hidden="true" size={20} strokeWidth={1.8} />
                  </span>
                  <small className="font-display text-[11px] tracking-[0.16em] text-slate-300">
                    0{index + 1}
                  </small>
                </div>
                <h3 className="mt-12 text-[18px] font-semibold tracking-[-0.02em] md:text-[20px]">
                  {pillar.title}
                </h3>
                <p className="mt-4 max-w-[360px] text-[13px] leading-6 text-slate-500">
                  {pillar.description}
                </p>
              </motion.li>
            )
          })}
        </ol>
      </section>

      <section
        className="mx-auto w-full max-w-[1400px] scroll-mt-10 pb-8"
        id="workspace-preview"
        aria-labelledby="landing-workspace-heading"
      >
        <motion.header
          className="flex flex-col justify-between gap-6 md:flex-row md:items-end"
          initial={revealInitial}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.35 }}
          transition={{ duration: 0.6, ease: [0.22, 1, 0.36, 1] }}
        >
          <div className="max-w-[760px]">
            <p className="mb-3 text-[10px] font-semibold tracking-[0.18em] text-[#6656cd]">
              ONE WORKSPACE
            </p>
            <h2
              className="font-art text-[30px] font-normal leading-[1.18] tracking-[-0.025em] text-[#10233f] md:text-[42px]"
              id="landing-workspace-heading"
            >
              复杂的数据流程，
              <br />
              在一个工作台里保持清晰
            </h2>
          </div>
          <p className="max-w-[420px] text-[13px] leading-6 text-slate-500 md:pb-1">
            从数据接入到质量审核，ARTIFEX
            把来源、进度、异常与下一步操作放在同一条工作链中
          </p>
        </motion.header>

        <motion.div
          className="mt-10 overflow-hidden rounded-[36px] border border-[#cfdcf0] bg-[#e7eef9] p-2 shadow-[0_40px_100px_-46px_rgba(49,74,137,0.42)] ring-1 ring-white/70 md:rounded-[44px] md:p-3"
          initial={cardRevealInitial}
          whileInView={cardRevealTarget}
          viewport={{
            once: true,
            amount: 0.14,
            margin: '0px 0px -6% 0px',
          }}
          transition={getCardRevealTransition(0.08)}
          aria-label="ARTIFEX 工作台界面示意"
        >
          <div className="overflow-hidden rounded-[29px] border border-white bg-white shadow-[0_18px_60px_-38px_rgba(15,23,42,0.38)] md:rounded-[34px]">
            <div className="flex h-16 items-center justify-between border-b border-slate-200 px-5 md:px-7">
              <div className="flex items-center gap-3">
                <span className="grid h-8 w-8 place-items-center rounded-xl bg-[#ece8ff]">
                  <img className="h-5 w-5" src="/favicon.svg" alt="" />
                </span>
                <strong className="font-display text-[12px] tracking-[0.13em]">
                  ARTIFEX
                </strong>
                <span className="hidden h-4 w-px bg-slate-200 sm:block" />
                <small className="hidden text-[10px] text-slate-400 sm:block">
                  岗位能力图谱工作台
                </small>
              </div>
              <span className="rounded-full border border-[#ded9ff] bg-[#f5f3ff] px-3 py-1.5 text-[9px] font-semibold tracking-[0.12em] text-[#6656cd]">
                界面示意
              </span>
            </div>

            <div className="grid min-h-[470px] md:grid-cols-[190px_1fr]">
              <aside className="hidden border-r border-slate-200 bg-[#fafbfe] p-4 md:block">
                <p className="px-3 pb-4 text-[9px] font-semibold tracking-[0.14em] text-slate-400">
                  WORKSPACE
                </p>
                {['Dashboard', '数据源', '任务中心', '审核中心'].map(
                  (item, index) => (
                    <div
                      className={
                        'mb-1.5 flex items-center gap-3 rounded-xl px-3 py-3 text-[11px] font-semibold ' +
                        (index === 0
                          ? 'bg-[#eeeaff] text-[#6656cd]'
                          : 'text-slate-400')
                      }
                      key={item}
                    >
                      <span
                        className={
                          'h-2 w-2 rounded-full ' +
                          (index === 0 ? 'bg-[#6656cd]' : 'bg-slate-200')
                        }
                        aria-hidden="true"
                      />
                      {item}
                    </div>
                  ),
                )}
              </aside>

              <div className="flex flex-col p-5 sm:p-7 md:p-9">
                <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
                  <div>
                    <p className="mb-2 text-[9px] font-semibold tracking-[0.16em] text-[#6656cd]">
                      PRODUCT MAP
                    </p>
                    <h3 className="text-[19px] font-semibold tracking-[-0.02em] md:text-[22px]">
                      从岗位数据，到能力应用
                    </h3>
                  </div>
                  <small className="text-[10px] text-slate-400">
                    一套持续演进的数据链路
                  </small>
                </div>

                <div className="mt-8 grid flex-1 gap-3 lg:grid-cols-3">
                  {productStages.map((stage, index) => {
                    const Icon = stage.icon

                    return (
                      <motion.article
                        className="relative flex min-h-[245px] flex-col rounded-[24px] border border-slate-200 bg-[#fcfcfe] p-5"
                        initial={
                          shouldReduceMotion
                            ? false
                            : { opacity: 0, y: 34, scale: 0.96 }
                        }
                        whileInView={{ opacity: 1, y: 0, scale: 1 }}
                        viewport={{ once: true, amount: 0.35 }}
                        transition={getCardRevealTransition(
                          0.2 + index * 0.1,
                        )}
                        key={stage.title}
                      >
                        <div className="flex items-center justify-between">
                          <span className="grid h-10 w-10 place-items-center rounded-2xl border border-[#e2ddff] bg-[#f2efff] text-[#6656cd]">
                            <Icon
                              aria-hidden="true"
                              size={19}
                              strokeWidth={1.8}
                            />
                          </span>
                          <small className="text-[9px] font-semibold tracking-[0.12em] text-slate-300">
                            0{index + 1}
                          </small>
                        </div>
                        <p className="mb-2 mt-6 text-[8px] font-semibold tracking-[0.14em] text-[#7668ce]">
                          {stage.eyebrow}
                        </p>
                        <h4 className="text-[15px] font-semibold">
                          {stage.title}
                        </h4>
                        <p className="mt-2 text-[11px] leading-5 text-slate-400">
                          {stage.description}
                        </p>
                        <div className="mt-auto flex flex-wrap gap-1.5 pt-5">
                          {stage.items.map((item) => (
                            <span
                              className="rounded-full border border-slate-200 bg-white px-2.5 py-1.5 text-[9px] font-semibold text-slate-500"
                              key={item}
                            >
                              {item}
                            </span>
                          ))}
                        </div>

                        {index < productStages.length - 1 && (
                          <span className="absolute -right-[11px] top-1/2 z-10 hidden h-6 w-6 -translate-y-1/2 place-items-center rounded-full border border-[#ded9ff] bg-white text-[#6656cd] shadow-sm lg:grid">
                            <ChevronRight aria-hidden="true" size={13} />
                          </span>
                        )}
                      </motion.article>
                    )
                  })}
                </div>
              </div>
            </div>
          </div>
        </motion.div>

        <motion.div
          className="mb-6 mt-16 flex flex-col items-start justify-between gap-8 rounded-[34px] border border-[#d8e2f1] bg-white/90 p-8 shadow-[0_30px_78px_-44px_rgba(54,79,140,0.34)] backdrop-blur-sm md:flex-row md:items-end md:p-11"
          initial={cardRevealInitial}
          whileInView={cardRevealTarget}
          viewport={{
            once: true,
            amount: 0.28,
            margin: '0px 0px -7% 0px',
          }}
          transition={getCardRevealTransition(0.06)}
        >
          <div className="max-w-[760px]">
            <p className="mb-3 text-[10px] font-semibold tracking-[0.18em] text-[#6656cd]">
              START WITH REAL DATA
            </p>
            <h2 className="font-art text-[30px] font-normal leading-[1.2] tracking-[-0.025em] text-[#10233f] md:text-[40px]">
              从一条岗位 JD，
              <br />
              开始构建可信的能力图谱
            </h2>
          </div>
          <a
            className="inline-flex shrink-0 items-center gap-2 rounded-full bg-[#0a152d] px-7 py-3.5 text-[13px] font-semibold text-white hover:text-white"
            href={getWorkspaceHref('data-sources')}
          >
            进入 ARTIFEX 工作台
            <ArrowRight aria-hidden="true" size={15} />
          </a>
        </motion.div>

        <motion.footer
          aria-label="ARTIFEX 产品与访问入口"
          className="mb-2 mt-6 overflow-hidden rounded-[34px] border border-[#152744] bg-[#08162d] px-7 py-8 text-white shadow-[0_32px_80px_-44px_rgba(15,37,82,0.72)] md:px-11 md:py-10"
          initial={cardRevealInitial}
          whileInView={cardRevealTarget}
          viewport={{ once: true, amount: 0.24 }}
          transition={getCardRevealTransition(0.04)}
        >
          <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_360px] lg:items-end">
            <div className="min-w-0">
              <p className="mb-4 text-[9px] font-semibold tracking-[0.2em] text-[#8fa5d1]">
                JOB DATA → CAPABILITY EVIDENCE
              </p>
              <ShinyText
                className="font-display text-[clamp(42px,7vw,92px)] font-medium leading-none tracking-[-0.055em]"
                color="#71809a"
                delay={2.4}
                shineColor="#f5f8ff"
                speed={5.4}
                spread={110}
                text="ARTIFEX"
              />
              <div className="mt-5 flex flex-wrap items-center gap-3 text-[9px] font-semibold tracking-[0.14em] text-slate-400">
                <span className="rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5">
                  V0.8.2 PREVIEW
                </span>
                <span>临时版本标识</span>
              </div>
            </div>

            <div className="rounded-[26px] border border-white/10 bg-white/[0.055] p-6 backdrop-blur-sm">
              <div className="mb-5 flex items-center justify-between">
                <span className="grid h-10 w-10 place-items-center rounded-2xl border border-white/10 bg-white/[0.06] text-[#b5c4ff]">
                  <LogIn aria-hidden="true" size={17} />
                </span>
                <span className="text-[9px] font-semibold tracking-[0.16em] text-slate-500">
                  ACCESS PORTAL
                </span>
              </div>
              <h2 className="font-display text-[19px] font-medium tracking-[-0.02em] text-white">
                登录入口已预留
              </h2>
              <p className="mt-3 text-[11px] leading-5 text-slate-400">
                组织账号、企业 SSO 与访问权限将在身份服务接入后启用
              </p>
              <a
                className="mt-6 inline-flex items-center gap-2 text-[11px] font-semibold text-[#c7d2ff] transition-colors hover:text-white"
                href="/login"
              >
                查看登录预留页
                <ArrowRight aria-hidden="true" size={13} />
              </a>
            </div>
          </div>

          <div className="mt-9 flex flex-col gap-3 border-t border-white/10 pt-5 text-[8px] font-semibold tracking-[0.14em] text-slate-500 sm:flex-row sm:items-center sm:justify-between">
            <span>ARTIFEX / 2026</span>
            <span>PUBLIC PREVIEW · IDENTITY RESERVED</span>
          </div>
        </motion.footer>
      </section>
    </main>
  )
}
