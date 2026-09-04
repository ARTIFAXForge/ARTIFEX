/**
 * 创建图谱快照。
 *
 * 从 GraphsPage 里搬出来，因为它现在有两个宿主：快照层的 GraphsPage，和目录层
 * 的 GraphWorkbench（快照目录页的「新建快照」按钮）。复制一份的代价不是多写一遍
 * 表单，而是「先重建再创建」这条不可逆动作的二次确认会在两处各演化一次。
 *
 * 失败态带着原始 error 交给 GraphApiErrorNotice：requestId、429 倒计时和出口
 * 都在那里，`catch` 里就地压成一句字符串会把这三样一起丢掉。
 */

import { Archive, X } from 'lucide-react'
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type RefObject,
} from 'react'

import { createGraphSnapshot } from './api'
import { GraphApiErrorNotice } from './GraphApiErrorNotice.tsx'
import { GraphsDialog } from './GraphsDialog.tsx'
import type {
  CreateGraphSnapshotInput,
  GraphSnapshotBuildResult,
} from './types'
import { useUiLanguage } from '../../i18n/uiLanguage.ts'

type SnapshotBuildState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotBuildResult }
  | { status: 'error'; error: unknown }

function snapshotInput(label: string, rebuild: boolean): CreateGraphSnapshotInput {
  return { rebuild, label: label.trim() || null }
}

/**
 * 「先重建再创建」会替换当前业务图谱，是不可逆动作，所以它不是一个复选框就完事：
 * 勾上之后提交只会走到这一步，真正发请求要再点一次。
 */
function RebuildConfirmation({
  onConfirm,
  onCancel,
}: {
  onConfirm: () => void
  onCancel: () => void
}) {
  const { text } = useUiLanguage()
  return (
    <div className="graphs-rebuild-confirmation" role="alert">
      <strong>{text('确认先重建再创建？', 'Rebuild before creating?')}</strong>
      <p>{text('这会替换当前业务图谱。', 'This replaces the current business graph.')}</p>
      <div>
        <button type="button" onClick={onConfirm}>{text('确认重建', 'Confirm rebuild')}</button>
        <button type="button" onClick={onCancel}>{text('取消', 'Cancel')}</button>
      </div>
    </div>
  )
}

export type CreateSnapshotDialogProps = {
  open: boolean
  onRequestClose: () => void
  /** 构建成功后由宿主决定去哪：记住它、把它落进 URL，或者两者都做。 */
  onCreated: (result: GraphSnapshotBuildResult) => void
}

type SnapshotFormProps = {
  labelInputRef: RefObject<HTMLInputElement | null>
  label: string
  rebuildFirst: boolean
  pending: CreateGraphSnapshotInput | null
  buildState: SnapshotBuildState
  onLabelChange: (value: string) => void
  onRebuildChange: (value: boolean) => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  onRetry: () => void
  onConfirmRebuild: () => void
  onCancelRebuild: () => void
  onRequestClose: () => void
}

function SnapshotForm({
  labelInputRef,
  label,
  rebuildFirst,
  pending,
  buildState,
  onLabelChange,
  onRebuildChange,
  onSubmit,
  onRetry,
  onConfirmRebuild,
  onCancelRebuild,
  onRequestClose,
}: SnapshotFormProps) {
  const { text } = useUiLanguage()
  return (
    <form className="graphs-snapshot-form" onSubmit={onSubmit}>
      <label>
        <span>{text('快照标签', 'Snapshot label')}</span>
        <input
          ref={labelInputRef}
          value={label}
          maxLength={200}
          placeholder={text('可选，便于识别用途', 'Optional label describing its purpose')}
          onChange={(event) => onLabelChange(event.target.value)}
        />
      </label>
      <label className="graphs-snapshot-form__check">
        <input
          type="checkbox"
          checked={rebuildFirst}
          onChange={(event) => onRebuildChange(event.target.checked)}
        />
        <span><strong>{text('创建前重建业务图谱', 'Rebuild business graph before creation')}</strong></span>
      </label>

      {buildState.status === 'error' && (
        <GraphApiErrorNotice
          error={buildState.error}
          classifyOptions={{ resource: text('图谱快照', 'graph snapshot') }}
          onRetry={onRetry}
        />
      )}

      {pending !== null && (
        <RebuildConfirmation
          onConfirm={onConfirmRebuild}
          onCancel={onCancelRebuild}
        />
      )}

      <footer className="graphs-dialog-actions">
        <button type="button" onClick={onRequestClose}>{text('取消', 'Cancel')}</button>
        <button
          type="submit"
          className="is-primary"
          disabled={buildState.status === 'loading'}
        >
          <Archive size={14} aria-hidden="true" />
          {buildState.status === 'loading' ? text('创建中…', 'Creating…') : text('创建快照', 'Create snapshot')}
        </button>
      </footer>
    </form>
  )
}

export function CreateSnapshotDialog({
  open,
  onRequestClose,
  onCreated,
}: CreateSnapshotDialogProps) {
  const { text } = useUiLanguage()
  const labelInputRef = useRef<HTMLInputElement>(null)
  const controllerRef = useRef<AbortController | null>(null)
  const requestGenerationRef = useRef(0)
  const [label, setLabel] = useState('')
  const [rebuildFirst, setRebuildFirst] = useState(false)
  const [pending, setPending] = useState<CreateGraphSnapshotInput | null>(null)
  const [buildState, setBuildState] = useState<SnapshotBuildState>({
    status: 'idle',
  })

  useEffect(() => () => {
    requestGenerationRef.current += 1
    controllerRef.current?.abort()
  }, [])

  useEffect(() => {
    if (open) return
    requestGenerationRef.current += 1
    controllerRef.current?.abort()
    controllerRef.current = null
  }, [open])

  // 重新打开时把上一次的失败与待确认清掉：留着的话，用户会对着一条讲的是
  // 上一次操作的报错填这一次的表单。在渲染期做，放进 effect 会先提交一帧
  // 带着旧报错的对话框。
  const [wasOpen, setWasOpen] = useState(open)
  if (wasOpen !== open) {
    setWasOpen(open)
    if (open) {
      setPending(null)
      if (buildState.status === 'error') setBuildState({ status: 'idle' })
    }
  }

  async function runBuild(input: CreateGraphSnapshotInput) {
    controllerRef.current?.abort()
    const controller = new AbortController()
    const generation = requestGenerationRef.current + 1
    requestGenerationRef.current = generation
    controllerRef.current = controller
    setPending(null)
    setBuildState({ status: 'loading' })

    try {
      const data = await createGraphSnapshot(input, controller.signal)
      if (controller.signal.aborted || requestGenerationRef.current !== generation) return
      setBuildState({ status: 'success', data })
      onCreated(data)
    } catch (error: unknown) {
      if (controller.signal.aborted || requestGenerationRef.current !== generation) return
      setBuildState({ status: 'error', error })
    }
  }

  function handleRequestClose() {
    requestGenerationRef.current += 1
    controllerRef.current?.abort()
    controllerRef.current = null
    setPending(null)
    setBuildState({ status: 'idle' })
    onRequestClose()
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input = snapshotInput(label, rebuildFirst)

    // 重建会替换当前业务图谱，是不可逆动作：必须先确认再发请求。
    if (input.rebuild) {
      setPending(input)
      return
    }

    void runBuild(input)
  }

  function handleRetry() {
    const input = snapshotInput(label, rebuildFirst)
    // 报错后用户仍可修改表单。若此时新勾选了「先重建」，重试也必须重新经过
    // 不可逆操作确认，不能借着普通创建的重试入口绕过确认。
    if (input.rebuild) {
      setPending(input)
      return
    }
    void runBuild(input)
  }

  return (
    <GraphsDialog
      open={open}
      className="graphs-action-dialog"
      labelledBy="graphs-create-dialog-title"
      initialFocusRef={labelInputRef}
      onRequestClose={handleRequestClose}
    >
      <article className="graphs-action-dialog__body">
        <header>
          <div>
            <h2 id="graphs-create-dialog-title">{text('创建图谱快照', 'Create graph snapshot')}</h2>
          </div>
          <button
            type="button"
            aria-label={text('关闭创建快照', 'Close create snapshot')}
            onClick={handleRequestClose}
          >
            <X size={17} aria-hidden="true" />
          </button>
        </header>

        <SnapshotForm
          labelInputRef={labelInputRef}
          label={label}
          rebuildFirst={rebuildFirst}
          pending={pending}
          buildState={buildState}
          onLabelChange={setLabel}
          onRebuildChange={(value) => {
            setRebuildFirst(value)
            setPending(null)
          }}
          onSubmit={handleSubmit}
          onRetry={handleRetry}
          onConfirmRebuild={() => {
            if (pending !== null) void runBuild(pending)
          }}
          onCancelRebuild={() => setPending(null)}
          onRequestClose={handleRequestClose}
        />
      </article>
    </GraphsDialog>
  )
}
