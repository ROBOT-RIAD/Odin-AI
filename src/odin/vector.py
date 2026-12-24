import logging
import time
from collections.abc import Collection, Sequence
from functools import lru_cache
from typing import Any, NotRequired, TypedDict

from pinecone import Pinecone, ServerlessSpec
from pinecone.exceptions import PineconeApiException

from odin.config import settings
from odin.observability import trace

log = logging.getLogger(__name__)


class VectorRecord(TypedDict):
    id: str
    values: list[float]
    metadata: NotRequired[
        dict[str, str | int | float | list[str] | list[int] | list[float]]
    ]


@lru_cache(maxsize=1)
def index() -> Any:
    """Return the initialized Pinecone index cached for this process."""
    config = settings()
    if not config.PINECONE_API_KEY.strip():
        raise RuntimeError("PINECONE_API_KEY is missing from .env")
    if not config.PINECONE_INDEX_NAME.strip():
        raise RuntimeError("PINECONE_INDEX_NAME is missing from .env")

    client = Pinecone(api_key=config.PINECONE_API_KEY)
    name = config.PINECONE_INDEX_NAME
    try:
        info = client.describe_index(name)
    except PineconeApiException as exc:
        if exc.status != 404:
            raise

        log.info(
            "Creating Pinecone index %s (dimension=%d, metric=cosine)",
            name,
            config.EMBED_DIM,
        )
        try:
            client.create_index(
                name=name,
                dimension=config.EMBED_DIM,
                metric="cosine",
                spec=ServerlessSpec(
                    cloud=config.PINECONE_CLOUD,
                    region=config.PINECONE_REGION,
                ),
            )
        except PineconeApiException as create_exc:
            if create_exc.status != 409:
                raise
        info = client.describe_index(name)

    if int(info.dimension) != config.EMBED_DIM:
        raise ValueError(
            f"Pinecone index {name} has dimension {info.dimension}; "
            f"expected {config.EMBED_DIM}. Use a different index name or "
            "a matching EMBED_DIM."
        )
    if str(info.metric).lower() != "cosine":
        raise ValueError(
            f"Pinecone index {name} must use cosine metric; got {info.metric}."
        )

    deadline = time.monotonic() + config.PINECONE_READY_TIMEOUT
    while not client.describe_index(name).status["ready"]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"Pinecone index {name} was not ready within "
                f"{config.PINECONE_READY_TIMEOUT} seconds."
            )
        time.sleep(min(3, remaining))

    log.info("Pinecone index %s is ready", name)
    return client.Index(name)


def namespace(tenant: str) -> str:
    if not tenant or not tenant.strip():
        raise ValueError("tenant must be a non-empty string")
    return f"tenant-{tenant}"


@trace("pinecone.upsert")
def upsert(tenant: str, records: Sequence[VectorRecord]) -> Any:
    return index().upsert(vectors=list(records), namespace=namespace(tenant))


@trace("pinecone.search")
def search(
    tenant: str,
    vector: list[float],
    groups: Collection[str],
    owner: str | None,
    limit: int = 5,
) -> list[dict[str, object]]:
    if limit <= 0:
        raise ValueError("limit must be greater than zero")

    filters: list[dict[str, object]] = []
    if groups:
        filters.append({"allowed_groups": {"$in": list(groups)}})
    if owner:
        filters.append({"owner_sub": {"$eq": owner}})
    if not filters:
        raise ValueError("search requires at least one group or an owner")

    result = index().query(
        vector=vector,
        top_k=limit,
        include_metadata=True,
        namespace=namespace(tenant),
        filter={"$or": filters},
    )
    return [
        {
            "id": match.id,
            "score": match.score,
            "metadata": match.metadata or {},
        }
        for match in result.matches
    ]


def delete_document(tenant: str, ids: Sequence[str]) -> None:
    if ids:
        index().delete(ids=list(ids), namespace=namespace(tenant))