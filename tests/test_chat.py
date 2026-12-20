from typing import Any

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from mrittika_rag_agent import app as app_module
from mrittika_rag_agent import graph, models
from mrittika_rag_agent.schemas import Understanding

LLM = {"apiKey": "sk-secret-value", "model": "test-model"}


class FakeModel:
    """Answers with fixed values and keeps what it was sent."""

    def __init__(self, understanding: dict[str, Any], reply: str | Exception) -> None:
        self.understanding = understanding
        self.reply = reply
        self.prompts: list[str] = []

    def with_structured_output(self, schema: type[Understanding], **_: Any) -> Any:
        return RunnableLambda(lambda _: schema.model_validate(self.understanding))

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.prompts.append(messages if isinstance(messages, str) else messages[0].content)
        if isinstance(self.reply, Exception):
            raise self.reply
        return AIMessage(self.reply)


def use(monkeypatch: pytest.MonkeyPatch, model: FakeModel) -> None:
    monkeypatch.setattr(graph, "chat_model", lambda _: model)
    monkeypatch.setattr(app_module, "chat_model", lambda _: model)


def ask(client: TestClient, message: str, **extra: Any) -> dict[str, Any]:
    response = client.post("/chat", json={"message": message, "locale": "en", **extra})
    assert response.status_code == 200, response.text
    return response.json()


MENU = {"intent": "menu", "search_query": "food within 1000", "filters": {"max_price": 1000}}


def test_needs_the_shared_token(client: TestClient) -> None:
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}):
        response = client.post("/chat", json={"message": "hi"}, headers=headers)
        assert response.status_code == 401


def test_invalid_input_never_echoes_keys(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "", "llm": {**LLM, "extra": 1}})
    assert response.status_code == 422
    assert "sk-secret" not in response.text


def test_answers_without_a_model(client: TestClient) -> None:
    body = ask(client, "1000 taka er modde ki ki food ache?")
    assert body["mode"] == "rules"
    assert "Beef Dala" in body["reply"] and "Chicken Roast" in body["reply"]
    assert "Beef Bhuna" not in body["reply"]
    assert [p["slug"] for p in body["products"]] == ["beef-dala", "roast"]
    assert body["products"][0]["price"] == "1000.00"


def test_unrelated_question_gets_an_invitation(client: TestClient) -> None:
    body = ask(client, "who won the world cup?")
    assert "outside my kitchen" in body["reply"]
    assert body["products"]


def test_model_sees_only_matching_dishes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = FakeModel(MENU, "Try Beef Dala from ৳1,000.")
    use(monkeypatch, model)
    body = ask(client, "food within 1000?", llm=LLM)
    assert body["mode"] == "llm"
    assert [p["slug"] for p in body["products"]] == ["beef-dala"]
    assert "Beef Dala" in model.prompts[0] and "Beef Bhuna" not in model.prompts[0]


@pytest.mark.parametrize(
    "reply",
    [
        "Beef Dala is only ৳650 today!",
        "",
        openai.APIConnectionError(request=httpx.Request("POST", "http://llm.test")),
    ],
)
def test_bad_model_answers_are_replaced(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, reply: str | Exception
) -> None:
    use(monkeypatch, FakeModel(MENU, reply))
    body = ask(client, "food within 1000?", llm=LLM)
    assert body["mode"] == "rules"
    assert "650" not in body["reply"] and "Beef Dala" in body["reply"]


def test_menu_is_embedded_once(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    batches: list[int] = []

    class Counting(DeterministicFakeEmbedding):
        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            batches.append(len(texts))
            return super().embed_documents(texts)

    monkeypatch.setattr(models, "embeddings", lambda _: Counting(size=8))
    use(monkeypatch, FakeModel(MENU, "Beef Dala"))
    for _ in range(2):
        ask(client, "food?", llm={**LLM, "embeddingModel": "e"})
    assert len(batches) == 1


def test_check_reports_a_problem_without_details(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = httpx.Request("POST", "http://llm.test")
    error = openai.AuthenticationError(
        "Incorrect API key provided: sk-secret-value",
        response=httpx.Response(401, request=request),
        body=None,
    )
    use(monkeypatch, FakeModel(MENU, error))
    response = client.post("/check", json={"llm": LLM})
    assert response.json() == {"model": "invalid_key", "embeddings": None}
