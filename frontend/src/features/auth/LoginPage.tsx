import {
  ArrowLeft,
  ArrowRight,
  Building2,
  LockKeyhole,
  ShieldCheck,
  Sparkles,
} from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'

export function LoginPage() {
  const prefersReducedMotion = useReducedMotion()
  const initialState = prefersReducedMotion
    ? false
    : { opacity: 0, y: 14 }

  return (
    <main className="min-h-screen bg-[linear-gradient(160deg,#dce8ff_0%,#f3f6fc_46%,#fbfbfd_100%)] p-3 text-[#0a1b33] sm:p-5 md:p-8">
      <motion.section
        aria-labelledby="login-heading"
        className="relative mx-auto grid min-h-[calc(100vh-64px)] w-full max-w-[1280px] overflow-hidden rounded-[42px] border border-white/80 bg-white/85 shadow-[0_38px_100px_-34px_rgba(33,64,126,0.28)] backdrop-blur-xl lg:grid-cols-[1.08fr_0.92fr]"
        initial={initialState}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
      >
        <aside className="relative hidden min-h-[680px] overflow-hidden bg-[#09172f] p-12 text-white lg:flex lg:flex-col lg:justify-between">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_28%_18%,rgba(99,84,216,0.46),transparent_30%),radial-gradient(circle_at_75%_52%,rgba(34,132,214,0.38),transparent_32%),linear-gradient(145deg,transparent_18%,rgba(255,255,255,0.03)_18.5%,transparent_19%)]" />
          <div className="absolute -right-20 top-1/3 h-72 w-72 rounded-[38%] border border-white/10 bg-white/[0.035] shadow-[0_0_90px_rgba(52,121,219,0.24)] [transform:rotate(28deg)]" />

          <a
            className="relative z-10 inline-flex w-fit items-center gap-3 text-white hover:text-white"
            href="/"
          >
            <span className="grid h-10 w-10 place-items-center rounded-2xl border border-white/10 bg-white/10">
              <Sparkles aria-hidden="true" size={18} />
            </span>
            <span className="font-display text-[13px] font-semibold tracking-[0.16em]">
              ARTIFEX
            </span>
          </a>

          <div className="relative z-10 max-w-[520px]">
            <p className="mb-4 text-[10px] font-semibold tracking-[0.2em] text-[#a9b7ff]">
              TRUSTED ACCESS LAYER
            </p>
            <h2 className="font-art text-[38px] font-normal leading-[1.16] tracking-[-0.035em] text-white xl:text-[46px]">
              让每一项岗位能力，
              <br />
              都有证据可循
            </h2>
            <p className="mt-6 max-w-[470px] text-[13px] leading-7 text-slate-300">
              可信数据，清晰协作，身份入口沿用同一套品牌语言，为后续组织账号、企业 SSO 与权限策略预留空间
            </p>
          </div>

          <div className="relative z-10 flex items-center gap-3 border-t border-white/10 pt-6 text-[11px] text-slate-400">
            <ShieldCheck aria-hidden="true" size={15} />
            身份能力尚未接入 · 不会提交或保存任何凭据
          </div>
        </aside>

        <div className="flex min-h-[660px] flex-col px-6 py-7 sm:px-10 md:px-14 lg:px-16 lg:py-10">
          <div className="flex items-center justify-between">
            <a
              className="inline-flex items-center gap-2 text-[12px] font-semibold text-slate-500 transition-colors hover:text-[#0a1b33]"
              href="/"
            >
              <ArrowLeft aria-hidden="true" size={14} />
              返回首页
            </a>
            <span className="rounded-full border border-[#ddd8ff] bg-[#f4f2ff] px-3 py-1.5 text-[9px] font-semibold tracking-[0.14em] text-[#6656cd]">
              PREVIEW
            </span>
          </div>

          <div className="my-auto w-full max-w-[420px] self-center py-12">
            <div className="mb-9">
              <span className="mb-6 grid h-12 w-12 place-items-center rounded-2xl border border-[#e0dcf7] bg-[#f4f2ff] text-[#6656cd] shadow-sm">
                <LockKeyhole aria-hidden="true" size={20} />
              </span>
              <p className="mb-2 text-[10px] font-semibold tracking-[0.18em] text-[#6656cd]">
                ARTIFEX IDENTITY
              </p>
              <h1
                className="font-display text-[30px] font-medium tracking-[-0.035em] text-[#10233f]"
                id="login-heading"
              >
                登录 ARTIFEX
              </h1>
              <p className="mt-3 text-[13px] leading-6 text-slate-500">
                使用组织账号进入岗位能力图谱工作台
              </p>
            </div>

            <div className="mb-4 rounded-[24px] border border-[#e0dcf7] bg-[#f8f7ff] p-5">
              <div className="flex items-center gap-3">
                <span className="grid h-10 w-10 place-items-center rounded-2xl bg-white text-[#6656cd] shadow-sm">
                  <ShieldCheck aria-hidden="true" size={17} />
                </span>
                <div>
                  <p className="text-[9px] font-semibold tracking-[0.14em] text-[#8173d4]">
                    ACCESS STATUS
                  </p>
                  <strong className="mt-1 block text-[13px] font-semibold text-[#273958]">
                    身份服务待接入
                  </strong>
                </div>
              </div>
              <p className="mt-4 text-[11px] leading-5 text-slate-500">
                组织账号、企业 SSO 与访问权限策略将在身份服务确定后接入
              </p>
            </div>

            <button
              className="flex h-12 w-full cursor-not-allowed items-center justify-center gap-2 rounded-full bg-[#0a152d] text-[12px] font-semibold text-white opacity-55"
              disabled
              type="button"
            >
              <Building2 aria-hidden="true" size={15} />
              使用企业账号继续
            </button>

            <a
              className="mt-3 flex h-12 w-full items-center justify-center gap-2 rounded-full border border-slate-200 bg-white text-[12px] font-semibold text-slate-600 transition-colors hover:border-[#c9c2ee] hover:text-[#6656cd]"
              href="/app"
            >
              查看当前工作台
              <ArrowRight aria-hidden="true" size={14} />
            </a>

            <p
              className="mt-7 rounded-2xl border border-[#e4e8f1] bg-[#f8faff] px-4 py-3 text-[11px] leading-5 text-slate-500"
              id="login-preview-note"
            >
              当前为登录入口预留页，不会收集或提交账号信息
            </p>
          </div>

          <div className="flex items-center justify-between border-t border-slate-200/70 pt-5 text-[9px] font-semibold tracking-[0.12em] text-slate-400">
            <span>ARTIFEX IDENTITY</span>
            <span>V0.8.2 PREVIEW</span>
          </div>
        </div>
      </motion.section>
    </main>
  )
}
