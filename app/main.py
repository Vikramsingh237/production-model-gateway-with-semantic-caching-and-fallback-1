from contextlib import asynccontextmanager
import json

from fastapi import Depends, FastAPI, HTTPException

from app.auth import require_api_key
from app.cache import SemanticCache, canonical_text
from app.config import settings
from app.language import detect_language
from app.models import ChatCompletionRequest, ChatCompletionResponse
from app.providers import ProviderRouter


router = ProviderRouter(
    settings.providers,
    settings.request_timeout_seconds,
    settings.retries,
    settings.language_routes,
)
cache = SemanticCache(settings.cache_threshold, settings.cache_ttl_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(
    title="Production Model Gateway",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/metrics", dependencies=[Depends(require_api_key)])
async def metrics():
    return {
        "semantic_cache_entries": len(cache._entries),
        "providers": [
            {
                "name": provider.name,
                "circuit_open": router.breakers[provider.name].is_open(),
            }
            for provider in router.providers
        ],
    }


@app.post(
    "/v1/chat/completions",
    response_model=ChatCompletionResponse,
    dependencies=[Depends(require_api_key)],
)
async def chat_completions(request: ChatCompletionRequest):
    if request.stream:
        raise HTTPException(status_code=501, detail="Streaming is not enabled")

    cache_key = canonical_text(request.messages)
    latest_user_message = next(
        (message.content for message in reversed(request.messages) if message.role == "user"),
        "",
    )
    language = detect_language(latest_user_message)
    cache_scope = json.dumps(
        {
            "model": request.model,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        },
        sort_keys=True,
    )
    cached = cache.get(cache_key, scope=cache_scope)
    if cached is not None:
        cached = dict(cached)
        cached["gateway"] = {
            "cache": "hit",
            "provider": "semantic-cache",
            "language": language,
        }
        return ChatCompletionResponse.model_validate(cached)

    try:
        response, provider_name = await router.complete(request, language)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    response = dict(response)
    response["gateway"] = {
        "cache": "miss",
        "provider": provider_name,
        "language": language,
    }
    validated = ChatCompletionResponse.model_validate(response)
    cache.put(cache_key, validated.model_dump(), scope=cache_scope)
    return validated
