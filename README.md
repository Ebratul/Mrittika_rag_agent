# Mrittika RAG agent

The menu assistant behind the chat on the [Mrittika Catering Service](https://github.com/Ebratul/Mrittika_frontend)
website. It answers questions such as "ajker khabar ki ki ache?" or "1000 taka er modde ki ki food ache?" from the
live menu, and meets unrelated questions with a friendly invitation to the food.

Python, FastAPI, LangChain, LangGraph and LangSmith.

## How it works

```
browser ──> backend POST /api/v1/chat ──> agent POST /chat
                                            │  understand   intent, budget, people, category
                                            │  retrieve     exact filters on the live menu + vector search
                                            │  generate     reply from those facts only
                                            └─ menu, areas, pages: read from the backend's public API
```

- **Prices are never the model's.** Budget, size and stock are filtered in code. A reply that quotes an amount
  missing from the retrieved facts is thrown away and answered by the built-in rules.
- **It works without an API key.** With no key, or when the provider fails, rules written in Python read the question
  (Bangla, English and romanised Bangla) and answer from the same live menu.
- **It stores nothing.** Model names and API keys are typed into the website's admin panel (Settings → Chatbot);
  the backend keeps them encrypted and sends them with each request. The menu is re-read every two minutes, so a dish
  added in the admin panel is known to the chat soon after.
- **Any OpenAI-compatible provider works**: OpenAI, Gemini, Groq, OpenRouter, Ollama and others, by setting its address.
  The model must support tool calling.
- **LangSmith tracing** is on when its key is set in the admin panel. Traces contain the customers' messages, not the
  API keys.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and the backend running.

```bash
cp .env.example .env         # set AGENT_TOKEN: openssl rand -hex 32
uv sync
uv run python -m mrittika_rag_agent        # http://127.0.0.1:8000
```

Then set these in the backend's `.env` and restart it:

```
CHATBOT_AGENT_URL=http://localhost:8000
CHATBOT_AGENT_TOKEN=<the same value as AGENT_TOKEN>
SETTINGS_ENCRYPTION_KEY=<openssl rand -hex 32>
```

With Docker: `docker build -t mrittika-rag-agent .` and `docker run --env-file .env -p 127.0.0.1:8000:8000
mrittika-rag-agent`. Keep the port private; only the backend should reach it.

On Vercel: import the repository and set `AGENT_TOKEN` and `BACKEND_API_URL` (the public `https://…/api/v1` address of
the backend; `localhost` does not work there). The entrypoint is in `pyproject.toml`. Every push to `main` is deployed.
In the backend set `CHATBOT_AGENT_URL` to the project's production address.

| Variable              | Default                        | Purpose                                     |
| --------------------- | ------------------------------ | ------------------------------------------- |
| `AGENT_TOKEN`         | required                       | Secret shared with the backend, 32+ characters |
| `BACKEND_API_URL`     | `http://localhost:4000/api/v1` | Where the menu is read from                 |
| `CATALOG_TTL_SECONDS` | `120`                          | How long a copy of the menu is used         |
| `HOST`, `PORT`        | `127.0.0.1`, `8000`            | Address to listen on                        |
| `LOG_LEVEL`           | `info`                         |                                             |

## Endpoints

| Method | Path      | Purpose                                                             |
| ------ | --------- | ------------------------------------------------------------------- |
| GET    | `/health` | Liveness                                                            |
| POST   | `/chat`   | `{message, history, locale, llm}` → `{reply, products, mode}`       |
| POST   | `/check`  | Tries a provider's key, model and embeddings for the admin panel    |

`/chat` and `/check` need `Authorization: Bearer <AGENT_TOKEN>`.

## Develop

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

| File         | What is in it                                             |
| ------------ | --------------------------------------------------------- |
| `graph.py`   | The LangGraph graph and the price check                   |
| `rules.py`   | Reading and answering questions without a model           |
| `catalog.py` | The live menu: loading, filtering, documents for search   |
| `models.py`  | Chat model, embeddings, vector index, LangSmith           |
| `prompts.py` | The two prompts                                           |
| `app.py`     | HTTP endpoints                                            |
| `asgi.py`    | The app object Vercel imports                             |
