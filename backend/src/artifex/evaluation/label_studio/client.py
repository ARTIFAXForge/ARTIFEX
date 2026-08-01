from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx2
from loguru import logger


class LabelStudioError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class LabelStudioClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_token: str,
        timeout_seconds: float = 30,
        max_retries: int = 3,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_token:
            raise ValueError("ARTIFEX_LABEL_STUDIO_API_TOKEN 未配置")
        self._max_retries = max_retries
        self._client = httpx2.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Token {api_token}"},
            timeout=timeout_seconds,
            transport=transport,
        )

    async def __aenter__(self) -> LabelStudioClient:
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def health(self) -> bool:
        value = await self._request("GET", "/api/projects/", params={"page_size": 1})
        return isinstance(value, (dict, list))

    async def list_projects(self) -> list[dict[str, Any]]:
        return [
            item
            async for item in self._paginate(
                "/api/projects/", params={"page_size": 100}
            )
        ]

    async def get_project(self, project_id: int) -> dict[str, Any]:
        return await self._dict("GET", f"/api/projects/{project_id}/")

    async def create_project(
        self,
        *,
        title: str,
        label_config: str,
        description: str,
    ) -> dict[str, Any]:
        return await self._dict(
            "POST",
            "/api/projects/",
            json={
                "title": title,
                "description": description,
                "label_config": label_config,
            },
        )

    async def update_project(
        self,
        project_id: int,
        *,
        label_config: str,
    ) -> dict[str, Any]:
        return await self._dict(
            "PATCH",
            f"/api/projects/{project_id}/",
            json={"label_config": label_config},
        )

    async def validate_label_config(
        self,
        project_id: int,
        label_config: str,
    ) -> dict[str, Any]:
        return await self._dict(
            "POST",
            f"/api/projects/{project_id}/validate/",
            json={"label_config": label_config},
        )

    async def list_tasks(
        self,
        project_id: int,
        *,
        only_annotated: bool | None = None,
        fields: str | None = "all",
        order: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "project": project_id,
            "page_size": 100,
        }
        if fields is not None:
            params["fields"] = fields
        if order is not None:
            params["order"] = order
        if only_annotated is not None:
            params["only_annotated"] = str(only_annotated).lower()
        tasks: list[dict[str, Any]] = []
        async for item in self._paginate("/api/tasks/", params=params):
            tasks.append(item)
            if limit is not None and len(tasks) >= limit:
                break
        return tasks

    async def get_task(self, task_id: int) -> dict[str, Any]:
        return await self._dict("GET", f"/api/tasks/{task_id}/")

    async def list_annotations(self, project_id: int) -> list[dict[str, Any]]:
        return [
            item
            async for item in self._paginate(
                "/api/annotations/",
                params={"project": project_id, "page_size": 100},
            )
        ]

    async def find_task_by_external_id(
        self,
        project_id: int,
        external_id: str,
    ) -> dict[str, Any] | None:
        for task in await self.list_tasks(project_id):
            data = task.get("data")
            if isinstance(data, dict) and data.get("external_id") == external_id:
                return task
        return None

    async def import_tasks(
        self,
        project_id: int,
        tasks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return await self._dict(
            "POST",
            f"/api/projects/{project_id}/import",
            params={"return_task_ids": "true"},
            json=tasks,
        )

    async def update_task_data(
        self,
        task_id: int,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._dict(
            "PATCH",
            f"/api/tasks/{task_id}/",
            json={"data": data},
        )

    async def update_prediction(
        self,
        prediction_id: int,
        prediction: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._dict(
            "PATCH",
            f"/api/predictions/{prediction_id}/",
            json=prediction,
        )

    async def import_predictions(
        self,
        project_id: int,
        predictions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return await self._dict(
            "POST",
            f"/api/projects/{project_id}/import/predictions",
            json=predictions,
        )

    async def create_annotation(
        self,
        task_id: int,
        *,
        result: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return await self._dict(
            "POST",
            f"/api/tasks/{task_id}/annotations/",
            json={"result": result, "was_cancelled": False, "ground_truth": False},
        )

    async def export_project(
        self,
        project_id: int,
        *,
        download_all_tasks: bool = True,
    ) -> list[dict[str, Any]]:
        value = await self._request(
            "GET",
            f"/api/projects/{project_id}/export",
            params={
                "exportType": "JSON",
                "download_all_tasks": str(download_all_tasks).lower(),
            },
        )
        if not isinstance(value, list) or not all(
            isinstance(item, dict) for item in value
        ):
            raise LabelStudioError("Label Studio 项目导出响应不是任务数组")
        return value

    async def _paginate(
        self,
        path: str,
        *,
        params: dict[str, Any],
    ) -> AsyncIterator[dict[str, Any]]:
        page = 1
        while True:
            value = await self._request("GET", path, params={**params, "page": page})
            items: Any
            if isinstance(value, list):
                items = value
                next_page = False
            elif isinstance(value, dict):
                items = value.get("results")
                if items is None:
                    items = value.get("tasks", [])
                page_size = int(params.get("page_size", 100))
                total = int(value.get("total", value.get("count", 0)) or 0)
                next_page = bool(value.get("next")) or page * page_size < total
            else:
                raise LabelStudioError("Label Studio 分页响应格式无效")
            if not isinstance(items, list):
                raise LabelStudioError("Label Studio 分页 results 不是数组")
            for item in items:
                if not isinstance(item, dict):
                    raise LabelStudioError("Label Studio 分页项不是对象")
                yield item
            if not next_page:
                return
            page += 1

    async def _dict(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        value = await self._request(method, path, **kwargs)
        if not isinstance(value, dict):
            raise LabelStudioError(f"{method} {path} 响应不是对象")
        return value

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.request(method, path, **kwargs)
            except (
                httpx2.TimeoutException,
                httpx2.NetworkError,
                httpx2.RemoteProtocolError,
            ) as error:
                if attempt >= self._max_retries:
                    raise LabelStudioError(
                        f"Label Studio 网络请求失败: {type(error).__name__}",
                        retryable=True,
                    ) from error
                await asyncio.sleep(min(2**attempt, 8))
                continue
            if response.status_code < 400:
                if response.status_code == 204 or not response.content:
                    return {}
                try:
                    return response.json()
                except ValueError as error:
                    raise LabelStudioError(
                        f"Label Studio 返回非 JSON: {method} {path}"
                    ) from error
            retryable = response.status_code in {408, 429, 500, 502, 503, 504}
            logger.warning(
                "Label Studio request failed method={} path={} status={} retryable={}",
                method,
                path,
                response.status_code,
                retryable,
            )
            if retryable and attempt < self._max_retries:
                await asyncio.sleep(min(2**attempt, 8))
                continue
            detail = response.text[:500]
            raise LabelStudioError(
                f"Label Studio API {method} {path} 失败 "
                f"({response.status_code}): {detail}",
                status_code=response.status_code,
                retryable=retryable,
            )
        raise AssertionError("unreachable")


__all__ = ["LabelStudioClient", "LabelStudioError"]
