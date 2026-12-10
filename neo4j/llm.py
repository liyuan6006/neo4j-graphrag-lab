"""OpenAI helpers: one client, the model names, and embeddings.

Models can be changed in .env:
    OPENAI_CHAT_MODEL=gpt-5.4-mini
    OPENAI_EMBED_MODEL=text-embedding-3-small
"""

import os
from functools import lru_cache

from openai import OpenAI

import db  # noqa: F401  (loads .env)

CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-5.4-mini")
EMBED_MODEL = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")


@lru_cache(maxsize=1)
def client() -> OpenAI:
    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is missing from .env")
    return OpenAI()


def embed(texts: list[str]) -> list[list[float]]:
    """Embed texts in batches of 100; returns one vector per text, in order."""
    vectors = []
    for start in range(0, len(texts), 100):
        batch = texts[start:start + 100]
        response = client().embeddings.create(model=EMBED_MODEL, input=batch)
        vectors.extend(item.embedding for item in response.data)
    return vectors


def parse(system: str, user: str, schema):
    """Ask the chat model for a structured answer that fits a Pydantic model."""
    response = client().responses.parse(
        model=CHAT_MODEL,
        input=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        text_format=schema,
    )
    return response.output_parsed
