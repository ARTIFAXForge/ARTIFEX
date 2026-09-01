import {
  BookOpen,
  Bot,
  BriefcaseBusiness,
  CheckSquare,
  ClipboardCheck,
  Clock3,
  Database,
  Download,
  Eye,
  EyeOff,
  FileText,
  FileUser,
  FlaskConical,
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
  | 'jobs'
  | 'matching'
  | 'evaluation'
  | 'extraction'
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
  database: Database,
  dictionary: BookOpen,
  imports: Download,
  resume: FileUser,
  review: CheckSquare,
  quality: WandSparkles,
  insights: FileText,
  graph: Network,
  jobs: BriefcaseBusiness,
  matching: UsersRound,
  evaluation: FlaskConical,
  extraction: ClipboardCheck,
  history: Clock3,
  settings: Settings2,
  more: MoreHorizontal,
  eye: Eye,
  'eye-off': EyeOff,
  trash: Trash2,
}

export function NavigationIcon({ name }: NavigationIconProps) {
  const Icon = sharedSidebarIcons[name]
  if (!Icon) return null

  return <Icon size={16} strokeWidth={1.65} aria-hidden="true" />
}
