"""The fetch client's settings as one small frozen value."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from fanfeed.config.settings import Settings


@dataclass(frozen=True)
class FetchConfig:
    """Timeouts, limits and the optional impersonation target name."""

    timeout_seconds: float = 20.0
    connect_timeout_seconds: float = 5.0
    max_response_bytes: int = 8 * 1024 * 1024
    max_redirects: int = 3
    impersonate: str | None = None

    def __post_init__(self) -> None:
        if not 0 < self.connect_timeout_seconds <= self.timeout_seconds:
            raise ValueError("connect timeout must be more than 0 and not above the total timeout")
        if self.max_response_bytes < 1:
            raise ValueError("max_response_bytes must be at least 1")
        if self.max_redirects < 0:
            raise ValueError("max_redirects cannot be negative")

    @classmethod
    def from_settings(cls, settings: "Settings") -> Self:
        return cls(
            timeout_seconds=settings.fetch_timeout_seconds,
            connect_timeout_seconds=settings.fetch_connect_timeout_seconds,
            max_response_bytes=settings.fetch_max_response_bytes,
            max_redirects=settings.fetch_max_redirects,
            impersonate=settings.fetch_impersonate,
        )
