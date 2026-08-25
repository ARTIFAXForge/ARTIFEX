"""Dashboard read models and orchestration.

The package intentionally avoids eager service imports so the PostgreSQL
repository can import the dependency-free dashboard schema during cold start.
"""

__all__: list[str] = []
