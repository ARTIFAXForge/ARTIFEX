from dishka import Provider, Scope, provide
from loguru import logger

from artifex.core.settings import Settings


class AppProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_logger(self) -> type(logger):
        return logger

    @provide(scope=Scope.APP)
    def provide_settings(self) -> Settings:
        return Settings()
