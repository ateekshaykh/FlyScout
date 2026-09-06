"""
Exploratory script: is FAISS worth using for data/airport_index.npz?

Loads the existing .npz (built by build_airport_index.py), builds an
IndexFlatIP over the city + airport vectors (exact inner-product search -
since the vectors are already L2-normalized, inner product == cosine
similarity, so this returns the *same* ranking airport_lookup.py's plain
`vectors @ query_vector` does today), embeds a few test queries, and prints
the top-k hits for each so you can compare against the brute-force numpy
result.

This is throwaway/exploratory - not wired into airport_lookup.py. Run it with the built-in demo queries:
    cd backend
    .venv\\Scripts\\python.exe scripts\\faiss_test.py

Or pass your own queries on the command line (each argument is one query):
    .venv\\Scripts\\python.exe scripts\\faiss_test.py "san fran" "tokio"
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import faiss
import numpy as np
from dotenv import load_dotenv
from openai import AsyncOpenAI

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from airport_data import load_airport_rows  # noqa: E402

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

INDEX_PATH = Path(__file__).resolve().parent.parent / "data" / "airport_index.npz"
EMBEDDING_MODEL = "text-embedding-3-small"
TOP_K = 5

TEST_QUERIES = ["tokio", "san fran", "londn", "santiago", "asdkjhasd", "JFK area"]


async def embed(client: AsyncOpenAI, text: str) -> np.ndarray:
    resp = await client.embeddings.create(model=EMBEDDING_MODEL, input=[text])
    vector = np.array(resp.data[0].embedding, dtype=np.float32)
    return vector / np.linalg.norm(vector)


def build_index(vectors: np.ndarray) -> faiss.Index:
    # Vectors are already L2-normalized (see build_airport_index.py), so
    # inner product == cosine similarity - IndexFlatIP is exact (no
    # approximation), just like the current numpy matmul.
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return index


def build_code_lookups() -> tuple[dict[str, str], dict[str, str]]:
    """city_name -> IATA code, airport_name -> IATA code, straight from the
    CSV (same fallback rule as airport_lookup.py: city_iata if the city has
    one, else the row's own airport iata). NOTE: this just takes the first
    row seen for a name, so it's a simplification for display purposes only
    - a name that's genuinely ambiguous across countries (e.g. "Santiago")
    only shows one of its codes here. See airport_lookup.py's
    _candidates_from_city_name_group for the real disambiguation logic."""
    city_code: dict[str, str] = {}
    airport_code: dict[str, str] = {}
    for row in load_airport_rows():
        code = (row["city_iata"] or row["iata"] or "").upper()
        if row["city_name"] and code:
            city_code.setdefault(row["city_name"], code)
        if row["airport_name"] and row["iata"]:
            airport_code.setdefault(row["airport_name"], row["iata"].upper())
    return city_code, airport_code


async def main() -> None:
    file_mb = INDEX_PATH.stat().st_size / (1024 * 1024)
    data = np.load(INDEX_PATH)
    print(f"Loaded {INDEX_PATH.name} ({file_mb:.2f} MB on disk): model={data['model']}")

    city_names = data["city_names"]
    city_vectors = data["city_vectors"]
    airport_names = data["airport_names"]
    airport_vectors = data["airport_vectors"]
    print(f"  city_vectors:    {city_vectors.shape} ({city_vectors.nbytes / 1024 / 1024:.2f} MB in memory)")
    print(f"  airport_vectors: {airport_vectors.shape} ({airport_vectors.nbytes / 1024 / 1024:.2f} MB in memory)")

    city_index = build_index(city_vectors)
    airport_index = build_index(airport_vectors)
    print(f"Built FAISS IndexFlatIP: {city_index.ntotal} city vecs, {airport_index.ntotal} airport vecs\n")

    city_code, _airport_code = build_code_lookups()
    client = AsyncOpenAI()

    # queries passed on the command line override the built-in demo list
    queries = sys.argv[1:] or TEST_QUERIES

    for query in queries:
        query_vector = await embed(client, query)
        q = query_vector.reshape(1, -1)

        t0 = time.perf_counter()
        city_scores, city_idx = city_index.search(q, TOP_K)
        faiss_ms = (time.perf_counter() - t0) * 1000

        # brute-force numpy, for comparison against today's airport_lookup.py behavior
        t0 = time.perf_counter()
        brute_scores = city_vectors @ query_vector
        brute_top = np.argsort(-brute_scores)[:TOP_K]
        numpy_ms = (time.perf_counter() - t0) * 1000

        top1_name = str(city_names[city_idx[0][0]])
        top1_code = city_code.get(top1_name, "?")

        print(f"{query!r} -> top match: {top1_code} ({top1_name})  [faiss {faiss_ms:.3f}ms, numpy {numpy_ms:.3f}ms]")
        for rank, (score, idx) in enumerate(zip(city_scores[0], city_idx[0]), start=1):
            name = str(city_names[idx])
            print(f"  faiss  #{rank}: {city_code.get(name, '?'):>4}  {name!r:40} score={score:.4f}")
        for rank, idx in enumerate(brute_top, start=1):
            name = str(city_names[idx])
            print(f"  numpy  #{rank}: {city_code.get(name, '?'):>4}  {name!r:40} score={brute_scores[idx]:.4f}")
        print()


if __name__ == "__main__":
    asyncio.run(main())
