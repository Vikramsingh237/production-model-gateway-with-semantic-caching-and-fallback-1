import os
from dataclasses import dataclass, field


def parse_language_routes(value: str) -> dict[str, tuple[str, ...]]:
    routes: dict[str, tuple[str, ...]] = {}
    for entry in value.split(";"):
        if not entry.strip():
            continue
        language, separator, provider_list = entry.partition(":")
        providers = tuple(name.strip() for name in provider_list.split(",") if name.strip())
        if not separator or not language.strip() or not providers:
            raise ValueError(
                "GATEWAY_LANGUAGE_ROUTES must use 'language:provider[,provider];...'"
            )
        routes[language.strip().lower()] = providers
    return routes


@dataclass(frozen=True)
class Settings:
    host: str = os.getenv("GATEWAY_HOST", "0.0.0.0")
    port: int = int(os.getenv("GATEWAY_PORT", "8000"))
    cache_threshold: float = float(os.getenv("GATEWAY_CACHE_THRESHOLD", "0.88"))
    cache_ttl_seconds: int = int(os.getenv("GATEWAY_CACHE_TTL_SECONDS", "3600"))
    request_timeout_seconds: float = float(os.getenv("GATEWAY_REQUEST_TIMEOUT_SECONDS", "30"))
    retries: int = int(os.getenv("GATEWAY_RETRIES", "2"))
    require_api_key: bool = os.getenv("GATEWAY_REQUIRE_API_KEY", "false").lower() == "true"
    providers: tuple[str, ...] = tuple(
        name.strip() for name in os.getenv("GATEWAY_PROVIDERS", "mock").split(",") if name.strip()
    )
    language_routes: dict[str, tuple[str, ...]] = field(
        default_factory=lambda: parse_language_routes(
            os.getenv("GATEWAY_LANGUAGE_ROUTES", "")
        )
    )


settings = Settings()
