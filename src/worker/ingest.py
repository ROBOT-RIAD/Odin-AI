import io
import logging
from collections.abc import Iterator
from pathlib import PurePosixPath
from urllib.parse import quote
from zipfile import BadZipFile

import httpx
import psycopg
from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from google.genai.errors import APIError
from pinecone.exceptions import PineconeException
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from odin.observability import initialize, trace

# These modules apply trace decorators during import.
initialize()

from odin.config import settings
from odin.db import audit, connection
from odin.llm_model import EmbeddingError, embed
from odin.vector import VectorRecord, upsert

log = logging.getLogger("odin.worker")


def parse(blob: bytes, suffix: str) -> list[tuple[int, str]]:
    if suffix == ".pdf":
        reader = PdfReader(io.BytesIO(blob))
        return [
            (page_number, page.extract_text() or "")
            for page_number, page in enumerate(reader.pages, start=1)
        ]
    if suffix == ".docx":
        document = Document(io.BytesIO(blob))
        text = "\n".join(paragraph.text for paragraph in document.paragraphs)
        return [(1, text)]
    return [(1, blob.decode("utf-8"))]


def chunks(text: str, size: int = 1200, overlap: int = 180) -> Iterator[str]:
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("size must be positive and overlap must be in [0, size)")

    text = " ".join(text.split())
    position = 0
    while position < len(text):
        end = position + size
        yield text[position:end]
        if end >= len(text):
            break
        position = end - overlap


def _download_cloudinary_asset(asset_id: str, max_bytes: int) -> bytes:
    if not asset_id:
        raise ValueError("Cloudinary asset ID must not be empty.")
    if max_bytes <= 0:
        raise ValueError("MAX_UPLOAD_BYTES must be greater than zero.")

    config = settings()
    download_url = (
        "https://api.cloudinary.com/v1_1/"
        f"{quote(config.CLOUDINARY_CLOUD_NAME, safe='')}/asset/download"
    )
    body = bytearray()
    with httpx.stream(
        "GET",
        download_url,
        params={"asset_id": asset_id, "attachment": "true"},
        auth=(config.CLOUDINARY_API_KEY, config.CLOUDINARY_API_SECRET),
        timeout=30.0,
        follow_redirects=False,
    ) as response:
        response.raise_for_status()
        content_length = response.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise ValueError("Cloudinary returned an invalid Content-Length.") from exc
            if declared_size > max_bytes:
                raise ValueError("Upload exceeds MAX_UPLOAD_BYTES.")

        for data in response.iter_bytes():
            if len(body) + len(data) > max_bytes:
                raise ValueError("Upload exceeds MAX_UPLOAD_BYTES.")
            body.extend(data)

    return bytes(body)


@trace("odin.worker.process_cloudinary_asset")
def process_cloudinary_asset(asset_id: str) -> None:
    """Ingest a Cloudinary asset stored in the legacy documents.s3_key field."""
    config = settings()
    with connection() as conn:
        document = conn.execute(
            "SELECT * FROM documents WHERE s3_key=%s FOR UPDATE",
            (asset_id,),
        ).fetchone()
        if not document or document["status"] == "ready":
            return
        if document["status"] not in ("pending", "failed"):
            return
        conn.execute(
            "UPDATE documents SET status='processing' WHERE id=%s",
            (document["id"],),
        )

    try:
        blob = _download_cloudinary_asset(asset_id, config.MAX_UPLOAD_BYTES)
        suffix = PurePosixPath(document["title"]).suffix.lower()
        if suffix == ".pdf" and not blob.startswith(b"%PDF"):
            raise ValueError("Invalid PDF file.")

        pages = parse(blob, suffix)
        parts = [
            (page_number, part)
            for page_number, text in pages
            for part in chunks(text)
            if part.strip()
        ]
        if not parts:
            raise ValueError(
                "No extractable text; scanned PDFs require an OCR service."
            )

        vectors: list[VectorRecord] = []
        for part_number, (page_number, part) in enumerate(parts):
            vectors.append(
                {
                    "id": (
                        f"{document['id']}:{document['current_version']}:"
                        f"{part_number}"
                    ),
                    "values": embed(part),
                    "metadata": {
                        "document_id": str(document["id"]),
                        "title": document["title"],
                        "page": page_number,
                        "text": part,
                        "owner_sub": document["owner_sub"],
                        "allowed_groups": document["allowed_groups"],
                    },
                }
            )

        for batch_start in range(0, len(vectors), 50):
            upsert(
                document["tenant_id"],
                vectors[batch_start : batch_start + 50],
            )

        with connection() as conn:
            conn.execute(
                "UPDATE documents SET status='ready' WHERE id=%s",
                (document["id"],),
            )
            audit(
                conn,
                document["owner_sub"],
                document["tenant_id"],
                "ingest_ready",
                {
                    "document_id": str(document["id"]),
                    "chunks": len(parts),
                },
            )
        log.info(
            "Ingested document %s with %d chunks",
            document["id"],
            len(parts),
        )
    except (
        httpx.HTTPError,
        psycopg.Error,
        APIError,
        PineconeException,
        PdfReadError,
        PackageNotFoundError,
        BadZipFile,
        OSError,
        UnicodeDecodeError,
        ValueError,
        EmbeddingError,
    ) as exc:
        if isinstance(exc, httpx.HTTPStatusError):
            log.error(
                "Cloudinary returned HTTP %d while ingesting document %s",
                exc.response.status_code,
                document["id"],
            )
        elif isinstance(exc, httpx.HTTPError):
            log.error(
                "Cloudinary download failed while ingesting document %s (%s)",
                document["id"],
                type(exc).__name__,
            )
        else:
            log.exception("Ingestion failed for document %s", document["id"])
        with connection() as conn:
            conn.execute(
                "UPDATE documents SET status='failed' WHERE id=%s",
                (document["id"],),
            )
        raise