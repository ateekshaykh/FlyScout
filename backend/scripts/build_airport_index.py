"""
One-time (or re-run-when-the-CSV-changes) index builder:
data/airports.csv -> data/airport_index.npz.

Usage:
    cd backend
    .venv\\Scripts\\python.exe scripts\\build_airport_index.py

Reads OPENAI_API_KEY from backend/.env (via python-dotenv), embeds every
DISTINCT city name and airport name found in the CSV with OpenAI's
text-embedding-3-small, and writes the resulting vectors (L2-normalized, so
a plain dot product at query time already equals cosine similarity) to
data/airport_index.npz alongside the names they belong to.

airport_lookup.py loads that .npz file (plus the CSV itself, for exact-match
lookups) at startup - no database involved, and no embedding calls at
startup, only per fuzzy query.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from airport_data import load_airport_rows, names_fingerprint  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

EMBEDDING_MODEL = "text-embedding-3-small"
OUT_PATH = Path(__file__).resolve().parent.parent / "data" / "airport_index.npz"
BATCH_SIZE = 200  # OpenAI accepts up to 2048 inputs/request; keep batches modest


async def _embed_all(client: AsyncOpenAI, texts: list[str]) -> np.ndarray:
    vectors: list[list[float]] = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i : i + BATCH_SIZE]
        resp = await client.embeddings.create(model=EMBEDDING_MODEL, input=batch)
        vectors.extend(item.embedding for item in resp.data)
        print(f"  embedded {min(i + BATCH_SIZE, len(texts))}/{len(texts)}")
    return np.array(vectors, dtype=np.float32)


async def main() -> None:
    rows = load_airport_rows()
    city_names = sorted({r["city_name"] for r in rows if r["city_name"]})
    airport_names = sorted({r["airport_name"] for r in rows if r["airport_name"]})

    client = AsyncOpenAI()

    print(f"Embedding {len(city_names)} distinct city names...")
    city_vectors = await _embed_all(client, city_names)
    city_vectors /= np.linalg.norm(city_vectors, axis=1, keepdims=True)

    print(f"Embedding {len(airport_names)} distinct airport names...")
    airport_vectors = await _embed_all(client, airport_names)
    airport_vectors /= np.linalg.norm(airport_vectors, axis=1, keepdims=True)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        OUT_PATH,
        model=np.array(EMBEDDING_MODEL),
        # Lets airport_lookup.py detect at startup when data/airports.csv has
        # drifted (a name added/removed/renamed) since this index was built,
        # instead of silently serving stale semantic-search results forever -
        # see airport_data.names_fingerprint's docstring.
        source_fingerprint=np.array(names_fingerprint(rows)),
        city_names=np.array(city_names),
        city_vectors=city_vectors,
        airport_names=np.array(airport_names),
        airport_vectors=airport_vectors,
    )
    print(f"Wrote {OUT_PATH} ({len(city_names)} city + {len(airport_names)} airport vectors).")


if __name__ == "__main__":
    asyncio.run(main())
