"""understand -> retrieve -> generate.

Budget, size and stock are exact filters on the live menu; the vector search only ranks what is
left and finds site facts. Every step has a fallback without a model, so the chat answers while no
key is set or the provider is down.
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.vectorstores import InMemoryVectorStore
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from . import rules
from .catalog import Catalog, Item, item_text
from .models import IndexCache, chat_model, classify, tracer
from .prompts import answer_prompt, understand_prompt
from .schemas import ChatRequest, ChatResponse, Locale, ModelConfig, ProductRef, Turn, Understanding

log = logging.getLogger(__name__)

# Below the backend's own limit, so a slow provider still ends in a built-in answer.
MODEL_BUDGET_SECONDS = 20.0
MAX_ITEMS = 40
MAX_FACTS = 6
MAX_CARDS = 6


class State(TypedDict, total=False):
    message: str
    history: list[Turn]
    locale: Locale
    understanding: Understanding
    items: list[Item]
    facts: list[str]
    reply: str
    mode: str


@dataclass
class Context:
    """Kept out of the state on purpose: the state is traced, and this holds the API keys."""

    catalog: Catalog
    indexes: IndexCache
    llm: ModelConfig | None
    deadline: float = field(default=0.0)

    def seconds_left(self) -> float:
        return max(self.deadline - asyncio.get_running_loop().time(), 0.0)


def _messages(state: State) -> list[BaseMessage]:
    earlier: list[BaseMessage] = [
        HumanMessage(t.content) if t.role == "user" else AIMessage(t.content)
        for t in state["history"]
    ]
    return [*earlier, HumanMessage(state["message"])]


async def understand(state: State, runtime: Runtime[Context]) -> State:
    context = runtime.context
    if context.llm:
        try:
            async with asyncio.timeout(context.seconds_left()):
                sorter = chat_model(context.llm).with_structured_output(
                    Understanding, method="function_calling"
                )
                prompt = SystemMessage(understand_prompt(context.catalog))
                result = await sorter.ainvoke([prompt, *_messages(state)])
            if isinstance(result, Understanding):
                slugs = {c.slug for c in context.catalog.categories}
                if result.filters.category not in slugs:
                    result.filters.category = None
                return {"understanding": result}
        except Exception as error:
            log.warning("Understanding fell back to rules: %s", classify(error))
    return {"understanding": rules.understand(state["message"], context.catalog)}


async def _index(context: Context) -> InMemoryVectorStore | None:
    if context.llm is None:
        return None
    try:
        async with asyncio.timeout(context.seconds_left()):
            return await context.indexes.get(context.llm, context.catalog)
    except Exception as error:
        log.warning("Vector search is off for this answer: %s", classify(error))
        return None


async def retrieve(state: State, runtime: Runtime[Context]) -> State:
    context, catalog = runtime.context, runtime.context.catalog
    wanted = state["understanding"]
    if wanted.intent == "menu":
        items = rules.named_items(wanted.search_query, catalog) or catalog.filter(wanted.filters)
    else:
        items = [i for i in catalog.items if i.available]
    # Popular first, and otherwise in the shop's own order.
    items = sorted(items, key=lambda i: not i.popular)
    facts = [d.page_content for d in catalog.facts]

    if wanted.intent in ("menu", "info") and (store := await _index(context)):
        try:
            async with asyncio.timeout(context.seconds_left()):
                found = await store.asimilarity_search(
                    wanted.search_query, k=len(catalog.documents)
                )
            rank = {d.metadata["slug"]: n for n, d in enumerate(found) if "slug" in d.metadata}
            items.sort(key=lambda i: rank.get(i.slug, len(rank)))
            facts = [d.page_content for d in found if d.metadata["type"] == "fact"]
        except Exception as error:
            log.warning("Vector search failed: %s", classify(error))
        facts = facts[:MAX_FACTS]
    return {"items": items, "facts": facts}


_AMOUNT = re.compile(r"(?:৳|tk\.?|taka)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:৳|taka|tk\b|টাকা)", re.I)


def amounts(text: str) -> set[int]:
    found = _AMOUNT.findall(text.translate(rules.DIGITS))
    return {int((a or b).replace(",", "")) for a, b in found}


def _facts_text(state: State) -> str:
    wanted, items = state["understanding"], state["items"]
    limit = MAX_ITEMS if wanted.intent == "menu" else 5
    lines = [f"- {item_text(i)}" for i in items[:limit]]
    if wanted.intent == "menu" and not lines:
        lines = ["- No dish matches what the customer asked for."]
    if len(items) > limit and wanted.intent == "menu":
        lines.append(f"- and {len(items) - limit} more at /shop")
    return "\n".join(
        ["Dishes:", *lines, "", "About the site:", *(f"- {f}" for f in state["facts"])]
    )


async def generate(state: State, runtime: Runtime[Context]) -> State:
    context, wanted = runtime.context, state["understanding"]
    if context.llm:
        facts = _facts_text(state)
        prompt = answer_prompt(wanted.intent, facts, state["locale"], context.llm.instructions)
        try:
            async with asyncio.timeout(context.seconds_left()):
                answer = await chat_model(context.llm).ainvoke(
                    [SystemMessage(prompt), *_messages(state)]
                )
            reply = answer.text.strip()
            known = amounts(facts) | amounts(state["message"])
            known |= {v for v in (wanted.filters.max_price, wanted.filters.min_price) if v}
            if reply and amounts(reply) <= known:
                return {"reply": reply, "mode": "llm"}
            log.warning("The model's answer was empty or quoted an unknown price; using rules")
        except Exception as error:
            log.warning("Answer fell back to rules: %s", classify(error))
    reply = rules.answer(state["message"], wanted, state["items"], context.catalog, state["locale"])
    return {"reply": reply, "mode": "rules"}


def build_graph() -> Any:
    graph = StateGraph(State, context_schema=Context)
    graph.add_node("understand", understand)
    graph.add_node("retrieve", retrieve)
    graph.add_node("generate", generate)
    graph.add_edge(START, "understand")
    graph.add_edge("understand", "retrieve")
    graph.add_edge("retrieve", "generate")
    graph.add_edge("generate", END)
    return graph.compile(name="mrittika-chat")


def _cards(state: State, locale: Locale) -> list[ProductRef]:
    """Dishes to show under the reply: the ones it names."""
    reply = state["reply"].lower()
    named = [i for i in state["items"] if i.name_bn in state["reply"] or i.name_en.lower() in reply]
    persons = state["understanding"].filters.persons
    cards = []
    for item in named[:MAX_CARDS]:
        price = item.price_for(persons)
        cards.append(
            ProductRef(
                slug=item.slug,
                name=item.name(locale),
                price=f"{price:.2f}" if price is not None else None,
                image_url=item.image_url,
            )
        )
    return cards


class Assistant:
    def __init__(self) -> None:
        self._graph = build_graph()
        self._indexes = IndexCache()

    async def reply(self, request: ChatRequest, catalog: Catalog) -> ChatResponse:
        deadline = asyncio.get_running_loop().time() + MODEL_BUDGET_SECONDS
        context = Context(catalog, self._indexes, request.llm, deadline)
        trace = tracer(request.llm)
        state = await self._graph.ainvoke(
            {"message": request.message, "history": request.history, "locale": request.locale},
            config={"callbacks": [trace] if trace else []},
            context=context,
        )
        return ChatResponse(
            reply=state["reply"], products=_cards(state, request.locale), mode=state["mode"]
        )
