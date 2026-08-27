from __future__ import annotations

from collections.abc import Mapping

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria
from sqlalchemy.sql.elements import BindParameter

from artifex.models.base import WorkspaceScoped


WORKSPACE_SESSION_KEY = "artifex_workspace_id"
SKIP_WORKSPACE_SCOPE = "artifex_skip_workspace_scope"


class WorkspaceScopeViolation(RuntimeError):
    """Raised when tenant-owned data is accessed without an explicit scope."""


_MISSING = object()


def _key_name(key: object) -> str | None:
    if isinstance(key, str):
        return key
    name = getattr(key, "name", None)
    return name if isinstance(name, str) else None


def _mapping_value(mapping: Mapping[object, object], key_name: str) -> object:
    for key, value in mapping.items():
        if _key_name(key) == key_name:
            return value
    return _MISSING


def _parameter_batches(parameters: object) -> tuple[Mapping[object, object], ...]:
    if isinstance(parameters, Mapping):
        return (parameters,)
    if isinstance(parameters, (list, tuple)) and all(
        isinstance(value, Mapping) for value in parameters
    ):
        return tuple(parameters)
    return ()


def _resolve_statement_value(
    value: object,
    parameters: Mapping[object, object],
) -> object:
    if not isinstance(value, BindParameter):
        return value
    parameter_value = _mapping_value(parameters, value.key)
    if parameter_value is not _MISSING:
        return parameter_value
    if not value.required:
        return value.value
    return _MISSING


def _insert_workspace_values(
    statement: object,
    parameters: object,
) -> tuple[object, ...]:
    external_batches = _parameter_batches(parameters)
    multi_values = getattr(statement, "_multi_values", ())
    if multi_values:
        values: list[object] = []
        for group in multi_values:
            if not isinstance(group, (list, tuple)):
                return (_MISSING,)
            for mapping in group:
                if not isinstance(mapping, Mapping):
                    return (_MISSING,)
                raw_value = _mapping_value(mapping, "workspace_id")
                values.append(
                    _resolve_statement_value(raw_value, {})
                    if raw_value is not _MISSING
                    else _MISSING
                )
        return tuple(values)

    embedded_values = getattr(statement, "_values", None)
    if isinstance(embedded_values, Mapping):
        raw_value = _mapping_value(embedded_values, "workspace_id")
        if raw_value is _MISSING:
            return (_MISSING,)
        batches = external_batches or ({},)
        return tuple(
            _resolve_statement_value(raw_value, batch) for batch in batches
        )

    if external_batches:
        return tuple(
            _mapping_value(batch, "workspace_id") for batch in external_batches
        )
    return (_MISSING,)


def _reject_workspace_assignment(
    statement: object,
    parameters: object = None,
    *,
    check_statement_values: bool,
) -> None:
    if check_statement_values:
        assignments = getattr(statement, "_values", None)
        if isinstance(assignments, Mapping):
            if _mapping_value(assignments, "workspace_id") is not _MISSING:
                raise WorkspaceScopeViolation("禁止通过 Core UPDATE 变更 Workspace 归属")
        if any(
            _mapping_value(batch, "workspace_id") is not _MISSING
            for batch in _parameter_batches(parameters)
        ):
            raise WorkspaceScopeViolation("禁止通过 Core UPDATE 变更 Workspace 归属")

    conflict_clause = getattr(statement, "_post_values_clause", None)
    conflict_assignments = getattr(conflict_clause, "update_values_to_set", None)
    if isinstance(conflict_assignments, Mapping):
        if _mapping_value(conflict_assignments, "workspace_id") is not _MISSING:
            raise WorkspaceScopeViolation("禁止通过 UPSERT 变更 Workspace 归属")


def _scope_bypassed(
    session: Session,
    execution_options: object | None = None,
) -> bool:
    if session.info.get(SKIP_WORKSPACE_SCOPE) is True:
        return True
    if execution_options is None:
        return False
    getter = getattr(execution_options, "get", None)
    return bool(getter and getter(SKIP_WORKSPACE_SCOPE))


def _touches_workspace_data(execute_state: ORMExecuteState) -> bool:
    for mapper in execute_state.all_mappers:
        model = mapper.class_
        if isinstance(model, type) and issubclass(model, WorkspaceScoped):
            return True

    table = getattr(execute_state.statement, "table", None)
    return table is not None and "workspace_id" in table.c


@event.listens_for(Session, "do_orm_execute")
def _apply_workspace_filter(execute_state: ORMExecuteState) -> None:
    session = execute_state.session
    workspace_id = session.info.get(WORKSPACE_SESSION_KEY)
    if _scope_bypassed(session, execute_state.execution_options):
        return
    if not workspace_id:
        if _touches_workspace_data(execute_state):
            raise WorkspaceScopeViolation(
                "访问 Workspace 数据前必须显式设置 Workspace scope"
            )
        return

    statement = execute_state.statement
    if execute_state.is_insert:
        table = getattr(statement, "table", None)
        if table is not None and "workspace_id" in table.c:
            workspace_values = _insert_workspace_values(
                statement,
                execute_state.parameters,
            )
            if any(value != workspace_id for value in workspace_values):
                raise WorkspaceScopeViolation(
                    "Core INSERT 必须显式写入当前 Workspace scope"
                )
            _reject_workspace_assignment(
                statement,
                check_statement_values=False,
            )
        return

    if execute_state.is_select:
        execute_state.statement = statement.options(
            with_loader_criteria(
                WorkspaceScoped,
                lambda model: model.workspace_id == workspace_id,
                include_aliases=True,
            )
        )
        return

    if execute_state.is_update or execute_state.is_delete:
        table = getattr(statement, "table", None)
        if table is not None and "workspace_id" in table.c:
            if execute_state.is_update:
                _reject_workspace_assignment(
                    statement,
                    execute_state.parameters,
                    check_statement_values=True,
                )
            execute_state.statement = statement.where(
                table.c.workspace_id == workspace_id
            )


@event.listens_for(Session, "before_flush")
def _bind_new_records_to_workspace(
    session: Session,
    _flush_context: object,
    _instances: object,
) -> None:
    if _scope_bypassed(session):
        return

    workspace_id = session.info.get(WORKSPACE_SESSION_KEY)
    if not workspace_id:
        if any(
            isinstance(instance, WorkspaceScoped)
            for instance in (*session.new, *session.dirty, *session.deleted)
        ):
            raise WorkspaceScopeViolation(
                "写入 Workspace 数据前必须显式设置 Workspace scope"
            )
        return

    for instance in session.new:
        if isinstance(instance, WorkspaceScoped):
            instance.workspace_id = workspace_id

    for instance in (*session.dirty, *session.deleted):
        if (
            isinstance(instance, WorkspaceScoped)
            and instance.workspace_id != workspace_id
        ):
            raise WorkspaceScopeViolation(
                "尝试在当前 Workspace 之外修改数据"
            )


def set_workspace_scope(session: object, workspace_id: str) -> None:
    if not workspace_id:
        raise WorkspaceScopeViolation("Workspace scope 不能为空")
    info = _writable_session_info(session)
    info.pop(SKIP_WORKSPACE_SCOPE, None)
    info[WORKSPACE_SESSION_KEY] = workspace_id


def set_workspace_scope_bypass(session: object) -> None:
    """Allow one trusted session to perform an explicit cross-workspace operation."""

    info = _writable_session_info(session)
    info.pop(WORKSPACE_SESSION_KEY, None)
    info[SKIP_WORKSPACE_SCOPE] = True


def _writable_session_info(session: object) -> dict[str, object]:
    info = getattr(session, "info", None)
    if isinstance(info, dict):
        return info
    replacement: dict[str, object] = {}
    try:
        setattr(session, "info", replacement)
    except (AttributeError, TypeError) as error:
        raise WorkspaceScopeViolation(
            "数据库 Session 不支持 Workspace scope"
        ) from error
    return replacement


def get_workspace_scope(session: object) -> str:
    info = getattr(session, "info", None)
    if isinstance(info, dict):
        workspace_id = info.get(WORKSPACE_SESSION_KEY)
        if isinstance(workspace_id, str) and workspace_id:
            return workspace_id
    raise WorkspaceScopeViolation(
        "访问 Workspace 数据前必须显式设置 Workspace scope"
    )


__all__ = [
    "SKIP_WORKSPACE_SCOPE",
    "WORKSPACE_SESSION_KEY",
    "WorkspaceScopeViolation",
    "get_workspace_scope",
    "set_workspace_scope",
    "set_workspace_scope_bypass",
]
