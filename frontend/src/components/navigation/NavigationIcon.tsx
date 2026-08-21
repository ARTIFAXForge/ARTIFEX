import {
  BookOpen,
  Bot,
  CheckSquare,
  ClipboardCheck,
  Clock3,
  Download,
  Eye,
  EyeOff,
  FileText,
  FileUser,
  LayoutGrid,
  MoreHorizontal,
  Network,
  Settings2,
  Trash2,
  UsersRound,
  WandSparkles,
  Workflow,
  type LucideIcon,
} from 'lucide-react'

export type NavigationIconName =
  | 'all'
  | 'dashboard'
  | 'agent'
  | 'database'
  | 'dictionary'
  | 'imports'
  | 'resume'
  | 'review'
  | 'quality'
  | 'insights'
  | 'graph'
  | 'matching'
  | 'evaluation'
  | 'history'
  | 'settings'
  | 'more'
  | 'eye'
  | 'eye-off'
  | 'trash'

type NavigationIconProps = {
  name: NavigationIconName
}

const sharedSidebarIcons: Partial<Record<NavigationIconName, LucideIcon>> = {
  all: LayoutGrid,
  dashboard: Workflow,
  agent: Bot,
  dictionary: BookOpen,
  imports: Download,
  resume: FileUser,
  review: CheckSquare,
  quality: WandSparkles,
  insights: FileText,
  graph: Network,
  matching: UsersRound,
  evaluation: ClipboardCheck,
  history: Clock3,
  settings: Settings2,
  more: MoreHorizontal,
  eye: Eye,
  'eye-off': EyeOff,
  trash: Trash2,
}

export function NavigationIcon({ name }: NavigationIconProps) {
  // The home rail uses the JD badge rather than a database glyph for data sources.
  if (name === 'database') {
    return <span className="task-workbench__resource-badge" aria-hidden="true">JD</span>
  }

  const Icon = sharedSidebarIcons[name]
  if (!Icon) return null

  return <Icon size={16} strokeWidth={1.65} aria-hidden="true" />
}
