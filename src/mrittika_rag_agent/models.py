"""Chat model, embeddings, vector index and tracing, built from what the admin typed in."""

import hashlib
import logging
from collections import OrderedDict
from functools import lru_cache

import openai
from langchain_core.language_models import BaseChatModel
from langchain_core.tracers.langchain import LangChainTracer
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langsmith import Client

from .catalog import Catalog
from .schemas import ModelConfig, Problem

log = logging.getLogger(__name__)

REQUEST_TIMEOUT = 10.0


def chat_model(config: ModelConfig) -> BaseChatModel:
    # No temperature or token limit: some models refuse either parameter.
    return ChatOpenAI(
        model=config.model,
        api_key=config.api_key,
        base_url=config.base_url,
        timeout=REQUEST_TIMEOUT,
        max_retries=0,
    )


def embeddings(config: ModelConfig) -> OpenAIEmbeddings | None:
    if not config.embedding_model:
        return None
    # The main key is never sent to a different embedding provider.
    key = config.embedding_api_key or (None if config.embedding_base_url else config.api_key)
    if key is None:
        return None
    return OpenAIEmbeddings(
        model=config.embedding_model,
        api_key=key,
        base_url=config.embedding_base_url or config.base_url,
        timeout=REQUEST_TIMEOUT,
        max_retries=0,
        # Send plain text: only OpenAI itself accepts the token ids sent otherwise.
        check_embedding_ctx_length=False,
    )


class IndexCache:
    """Vector indexes by embedding model and menu text, so an unchanged menu is embedded once."""

    def __init__(self, size: int = 4) -> None:
        self._size = size
        self._stores: OrderedDict[str, InMemoryVectorStore] = OrderedDict()

    async def get(self, config: ModelConfig, catalog: Catalog) -> InMemoryVectorStore | None:
        model = embeddings(config)
        if model is None or not catalog.documents:
            return None
        digest = hashlib.sha256()
        for part in (
            config.embedding_model or "",
            config.embedding_base_url or config.base_url or "",
            *(d.page_content for d in catalog.documents),
        ):
            digest.update(part.encode() + b"\0")
        key = digest.hexdigest()
        if store := self._stores.get(key):
            self._stores.move_to_end(key)
            # The vectors stay valid when the key changes; the query must use the current key.
            store.embedding = model
            return store
        store = InMemoryVectorStore(model)
        await store.aadd_documents(list(catalog.documents))
        self._stores[key] = store
        while len(self._stores) > self._size:
            self._stores.popitem(last=False)
        log.info("Indexed %d documents", len(catalog.documents))
        return store


@lru_cache(maxsize=4)
def _langsmith(api_key: str) -> Client:
    return Client(api_key=api_key)


def tracer(config: ModelConfig | None) -> LangChainTracer | None:
    if config is None or config.langsmith_api_key is None:
        return None
    return LangChainTracer(
        project_name=config.langsmith_project or "mrittika-rag-agent",
        client=_langsmith(config.langsmith_api_key.get_secret_value()),
    )


def classify(error: Exception) -> Problem:
    match error:
        case openai.AuthenticationError() | openai.PermissionDeniedError():
            return "invalid_key"
        case openai.NotFoundError():
            return "not_found"
        case openai.RateLimitError():
            return "rate_limited"
        case openai.APIConnectionError() | TimeoutError():
            return "unreachable"
        case _:
            return "rejected"
