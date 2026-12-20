"""The app object for Vercel, which imports one; `python -m mrittika_rag_agent` uses the factory."""

from .app import create_app

app = create_app()
