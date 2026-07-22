import type {
  CreateOccupationFieldInput,
  UpdateOccupationFieldInput,
} from './api'

export type OccupationFieldFormMode = 'create' | 'edit'

export type OccupationFieldFormValues = {
  code: string
  displayName: string
  description: string
}

export type OccupationFieldFormErrors = Partial<
  Record<keyof OccupationFieldFormValues, string>
>

type InvalidOccupationFieldFormResult =
  | {
      valid: false
      errors: OccupationFieldFormErrors
    }

type ValidOccupationFieldFormResult<TInput> = {
  valid: true
  errors: OccupationFieldFormErrors
  input: TInput
}

type OccupationFieldFormResult =
  | InvalidOccupationFieldFormResult
  | ValidOccupationFieldFormResult<CreateOccupationFieldInput>
  | ValidOccupationFieldFormResult<UpdateOccupationFieldInput>

const fieldCodePattern = /^[a-z][a-z0-9_]*$/

export function validateOccupationFieldForm(
  mode: 'create',
  values: OccupationFieldFormValues,
):
  | InvalidOccupationFieldFormResult
  | ValidOccupationFieldFormResult<CreateOccupationFieldInput>
export function validateOccupationFieldForm(
  mode: 'edit',
  values: OccupationFieldFormValues,
):
  | InvalidOccupationFieldFormResult
  | ValidOccupationFieldFormResult<UpdateOccupationFieldInput>
export function validateOccupationFieldForm(
  mode: OccupationFieldFormMode,
  values: OccupationFieldFormValues,
): OccupationFieldFormResult {
  const code = values.code.trim()
  const displayName = values.displayName.trim()
  const description = values.description.trim()
  const errors: OccupationFieldFormErrors = {}

  if (mode === 'create') {
    if (!code) {
      errors.code = '请输入领域代码'
    } else if (code.length > 64 || !fieldCodePattern.test(code)) {
      errors.code =
        '使用小写字母开头，仅包含小写字母、数字和下划线，最多 64 个字符'
    }
  }

  if (!displayName) {
    errors.displayName = '请输入显示名称'
  } else if (displayName.length > 100) {
    errors.displayName = '显示名称不能超过 100 个字符'
  }

  if (Object.keys(errors).length > 0) {
    return { valid: false, errors }
  }

  if (mode === 'create') {
    return {
      valid: true,
      errors,
      input: {
        code,
        display_name: displayName,
        ...(description ? { description } : {}),
      },
    }
  }

  return {
    valid: true,
    errors,
    input: {
      display_name: displayName,
      description: description || null,
    },
  }
}
