from dishka import Provider, Scope, provide
from loguru import logger


class AppProvider(Provider):
    @provide(scope=Scope.APP)
    def provide_logger(self) -> type(logger):
        return logger
