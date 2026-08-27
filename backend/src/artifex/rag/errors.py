"""Typed errors for predictable provider and pipeline failure handling."""


class DynamicKnowledgeError(RuntimeError):
    pass


class TaskPlanningError(DynamicKnowledgeError):
    """自然语言任务无法安全解释或规划时抛出。"""



class SearchConfigurationError(DynamicKnowledgeError):
    pass


class SearchProviderError(DynamicKnowledgeError):
    pass


class SearchTimeoutError(SearchProviderError):
    pass


class SearchRateLimitError(SearchProviderError):
    pass


class SearchInvalidResponseError(SearchProviderError):
    pass


class FetchError(DynamicKnowledgeError):
    pass


class ContentExtractionError(FetchError):
    pass


class EvidenceValidationError(DynamicKnowledgeError):
    pass


class KnowledgeStoreError(DynamicKnowledgeError):
    pass
