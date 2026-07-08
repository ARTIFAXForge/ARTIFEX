from dishka import AsyncContainer, make_async_container

from artifex.ioc.provider import AppProvider


def create_container() -> AsyncContainer:
    return make_async_container(
        AppProvider(),
    )