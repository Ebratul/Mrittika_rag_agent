"""The contract with the backend, and the values that move through the graph."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic.alias_generators import to_camel

Locale = Literal["bn", "en"]
Intent = Literal["menu", "info", "greeting", "off_topic"]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class ModelConfig(ApiModel):
    """Model access from the admin panel. Any OpenAI-compatible provider works."""

    model_config = ConfigDict(protected_namespaces=())

    api_key: SecretStr
    base_url: str | None = None
    model: str
    embedding_api_key: SecretStr | None = None
    embedding_base_url: str | None = None
    embedding_model: str | None = None
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str | None = None
    instructions: str | None = None


class Turn(ApiModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)


class ChatRequest(ApiModel):
    message: str = Field(min_length=1, max_length=500)
    history: list[Turn] = Field(default_factory=list, max_length=10)
    locale: Locale = "bn"
    llm: ModelConfig | None = None


class ProductRef(ApiModel):
    slug: str
    name: str
    price: str | None
    image_url: str | None


class ChatResponse(ApiModel):
    reply: str
    products: list[ProductRef]
    # "llm" when the model answered, "rules" when the built-in answers did.
    mode: Literal["llm", "rules"]


# What went wrong with a provider, without its message: that can quote part of the key.
Problem = Literal["invalid_key", "not_found", "rate_limited", "unreachable", "rejected"]


class CheckRequest(ApiModel):
    llm: ModelConfig


class CheckResponse(ApiModel):
    """The admin's test button. `None` means that part works, or is not configured."""

    model: Problem | None
    embeddings: Problem | None


class MenuFilters(BaseModel):
    """What the customer narrowed the menu down to."""

    max_price: int | None = Field(default=None, description="Highest price in taka, if stated")
    min_price: int | None = Field(default=None, description="Lowest price in taka, if stated")
    persons: int | None = Field(default=None, description="Number of people to feed, if stated")
    category: str | None = Field(
        default=None, description="One of the listed category slugs, only if clearly asked for"
    )
    available_only: bool = Field(
        default=True, description="False only when asking about items that are out of stock"
    )


class Understanding(BaseModel):
    """How to handle the customer's latest message."""

    intent: Intent = Field(
        description=(
            "menu: food, prices, availability, recommendations, dala, set or program menus. "
            "info: ordering, delivery, payment, booking, contact or the business. "
            "greeting: hello, thanks or small talk. off_topic: anything unrelated to the site."
        )
    )
    search_query: str = Field(description="The question on its own, with follow-ups resolved")
    filters: MenuFilters = Field(default_factory=MenuFilters)
