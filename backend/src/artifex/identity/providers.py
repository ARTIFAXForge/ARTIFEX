from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class IdentityAssertion:
    """Provider-neutral identity returned after an external credential check."""

    provider: str
    subject: str
    email: str | None = None
    display_name: str | None = None


class IdentityProvider(Protocol):
    """Extension boundary for local passwords, OIDC, SAML, or another SSO."""

    @property
    def name(self) -> str: ...

    async def authenticate(self, credential: object) -> IdentityAssertion: ...


class IdentityProviderRegistry:
    def __init__(self, providers: tuple[IdentityProvider, ...] = ()) -> None:
        self._providers = {provider.name: provider for provider in providers}

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))

    def get(self, name: str) -> IdentityProvider:
        try:
            return self._providers[name]
        except KeyError as error:
            raise LookupError(f"未知身份提供方: {name}") from error


__all__ = [
    "IdentityAssertion",
    "IdentityProvider",
    "IdentityProviderRegistry",
]
