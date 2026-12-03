"""DigiKey's consumption headers: X-BurstLimit-* (per minute), X-RateLimit-* (per day), Retry-After on a 429."""

from collections.abc import Mapping
from dataclasses import dataclass

DIGIKEY_DAILY_REQUESTS_KEPT_IN_RESERVE = 100


def _integer_header(headers: Mapping[str, str], name: str) -> int | None:
    text = headers.get(name.lower())
    if text is None:
        return None
    try:
        return int(text.strip())
    except ValueError:
        return None


@dataclass(frozen=True)
class RateLimitStatus:
    """None means DigiKey did not send that header (or sent something unreadable), never a guess."""

    burst_limit_per_minute: int | None = None
    burst_remaining: int | None = None
    daily_limit: int | None = None
    daily_remaining: int | None = None
    retry_after_seconds: int | None = None

    @classmethod
    def from_lowercased_headers(cls, headers: Mapping[str, str]) -> 'RateLimitStatus':
        return cls(
            burst_limit_per_minute=_integer_header(headers, 'X-BurstLimit-Limit'),
            burst_remaining=_integer_header(headers, 'X-BurstLimit-Remaining'),
            daily_limit=_integer_header(headers, 'X-RateLimit-Limit'),
            daily_remaining=_integer_header(headers, 'X-RateLimit-Remaining'),
            retry_after_seconds=_integer_header(headers, 'Retry-After'),
        )
