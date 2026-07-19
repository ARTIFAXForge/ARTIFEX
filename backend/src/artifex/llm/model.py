from urllib.parse import urlparse

from openai import AsyncOpenAI
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.deepseek import DeepSeekProvider
from pydantic_ai.providers.openai import OpenAIProvider

from artifex.core.settings import Settings


def create_llm_model(
    settings: Settings,
) -> tuple[Model, AsyncOpenAI]:
    """
    创建项目使用的大模型及其底层 OpenAI 客户端。

    返回底层客户端是为了在应用关闭时正确释放连接。
    """
    client = AsyncOpenAI(
        api_key=settings.llm_api_key.get_secret_value(),
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )

    hostname = urlparse(settings.llm_base_url).hostname
    provider = (
        DeepSeekProvider(openai_client=client)
        if hostname == "api.deepseek.com"
        else OpenAIProvider(openai_client=client)
    )
    model = OpenAIChatModel(settings.llm_model, provider=provider)

    return model, client


__all__ = ["create_llm_model"]
