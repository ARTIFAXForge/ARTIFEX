"""Errors raised at the Microsoft GraphRAG integration boundary."""


class GraphRAGError(RuntimeError):
    """Base class for vendor-isolated GraphRAG failures."""


class GraphRAGConfigurationError(GraphRAGError):
    pass


class GraphRAGIndexError(GraphRAGError):
    pass


class GraphRAGQueryError(GraphRAGError):
    pass


class GraphRAGArtifactValidationError(GraphRAGIndexError):
    pass


__all__ = [
    "GraphRAGArtifactValidationError", "GraphRAGConfigurationError",
    "GraphRAGError", "GraphRAGIndexError", "GraphRAGQueryError",
]
