import { Sparkles } from 'lucide-react'
import './conversation.css'

/**
 * 起手提示。
 *
 * 这些不是「四条工具链」——后端的 `workflow_name` 只做格式校验，planner 不按它
 * 分叉。它们只是把一句好指令的样子写出来，点一下填进草稿，用户可以随便改。
 * 措辞刻意贴着运行时真正注册的工具（岗位检索、能力图谱、人岗匹配、新兴岗位）。
 */
const starters: readonly string[] = [
  '帮我分析「AI 应用工程师」这个岗位近半年的能力要求变化',
  '给这份简历找出最匹配的 3 个在招岗位，并说明差距',
  '生成「数据工程师」的能力图谱，重点标出必备技能',
  '看看最近有哪些新兴岗位值得我们提前布局',
]

export type EmptyHeroProps = {
  disabled: boolean
  onPick: (text: string) => void
}

/** 空会话的居中形态：标记 + 一句话 + 四条起手提示，下面接输入卡。 */
export function EmptyHero({ disabled, onPick }: EmptyHeroProps) {
  return (
    <div className="dsh-hero">
      <div className="dsh-hero__headline">
        <span className="dsh-hero__mark" aria-hidden="true">
          <Sparkles size={18} strokeWidth={1.8} />
        </span>
        <span>今天想让 Agent 做什么？</span>
      </div>
      <p className="dsh-hero__sub">
        描述目标即可。需要动数据的操作会先停下来问你，不会先斩后奏。
      </p>
      <div className="dsh-hero__prompts">
        {starters.map((starter) => (
          <button
            key={starter}
            type="button"
            className="dsh-hero__prompt"
            disabled={disabled}
            onClick={() => onPick(starter)}
          >
            {starter}
          </button>
        ))}
      </div>
    </div>
  )
}
