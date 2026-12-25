import tempfile
import uuid
from pathlib import Path
from uuid import UUID

import httpx
import psycopg
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from odin.observability import initialize

initialize()

from odin.cloudinary import delete_file, upload_file
from odin.config import settings
from odin.demo_context import Principal, principal
from odin.db import audit, connection
from odin.graph import chat
from odin.guardrails import check_input, classify_input
from odin.llm_model import EmbeddingError
from odin.memory import history, list_messages, save_turn
from worker.ingest import process_cloudinary_asset

app = FastAPI(title="Odin AI", docs_url="/api/docs", version="0.1.0")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
app.mount(
    "/static",
    StaticFiles(directory=Path(__file__).parent / "static"),
    name="static",
)


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: UUID | None = None


class CompleteUpload(BaseModel):
    document_id: UUID


class Feedback(BaseModel):
    rating: int = Field(ge=-1, le=1)
    note: str = Field(default="", max_length=500)


class ApprovalDecision(BaseModel):
    approve: bool


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
APPROVAL_KEYWORDS = ("delete", "export", "send to", "update policy")
BLOCKED_OUTPUT = (
    "The response was blocked by the sensitive-data output guardrail."
)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    return (
        "<!doctype html><html><head><title>Odin AI</title></head>"
        "<body><h1>Odin AI</h1><p>Single-workspace demo API</p>"
        "<p>Authentication is not configured; do not expose this demo publicly.</p>"
        '<p><a href="/api/docs">Open API docs</a></p></body></html>'
    )

@app.get("/frontend", response_class=HTMLResponse)
def frontend(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"mode": "single-workspace demo"},
    )


@app.get("/health/live")
def live() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready")
def ready() -> dict[str, str]:
    try:
        with connection() as conn:
            conn.execute("SELECT 1").fetchone()
    except psycopg.Error as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ready"}


@app.post("/api/documents/uploads", status_code=201)
def create_upload(
    file: UploadFile = File(...),
    current_principal: Principal = Depends(principal),
) -> dict[str, str]:
    config = settings()
    supplied_name = (file.filename or "").replace("\\", "/")
    filename = Path(supplied_name).name
    suffix = Path(filename).suffix.lower()
    if not filename or len(filename) > 180:
        raise HTTPException(400, "Filename must be 1-180 characters.")
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Allowed types: PDF, DOCX, TXT, MD.")
    if config.MAX_UPLOAD_BYTES <= 0:
        raise RuntimeError("MAX_UPLOAD_BYTES must be greater than zero.")

    content = file.file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(content) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Upload exceeds MAX_UPLOAD_BYTES.")

    document_id = uuid.uuid4()
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir) / f"upload{suffix}"
        temp_path.write_bytes(content)
        asset = upload_file(
            temp_path,
            folder=f"odin/{current_principal.tenant}",
        )

    try:
        with connection() as conn:
            conn.execute(
                """
                INSERT INTO documents
                    (id, tenant_id, title, owner_sub, allowed_groups, s3_key,
                     status, current_version)
                VALUES (%s, %s, %s, %s, %s, %s, 'pending', 1)
                """,
                (
                    document_id,
                    current_principal.tenant,
                    filename,
                    current_principal.subject,
                    list(current_principal.groups),
                    asset.asset_id,
                ),
            )
            audit(
                conn,
                current_principal.subject,
                current_principal.tenant,
                "upload_requested",
                {
                    "document_id": str(document_id),
                    "storage": "cloudinary",
                },
            )
    except psycopg.Error:
        delete_file(asset.public_id, asset.resource_type)
        raise

    return {"document_id": str(document_id), "status": "pending"}


@app.post("/api/documents/complete")
def complete_upload(
    body: CompleteUpload,
    current_principal: Principal = Depends(principal),
) -> dict[str, str]:
    with connection() as conn:
        document = conn.execute(
            """
            SELECT s3_key, status FROM documents
            WHERE id=%s AND tenant_id=%s
            """,
            (body.document_id, current_principal.tenant),
        ).fetchone()
    if not document:
        raise HTTPException(404, "Document not found.")
    if document["status"] == "ready":
        return {"status": "ready"}
    if document["status"] == "processing":
        raise HTTPException(409, "Document is already processing.")
    if document["status"] not in ("pending", "failed"):
        raise HTTPException(409, "Document cannot be ingested in its current state.")

    try:
        process_cloudinary_asset(document["s3_key"])
    except httpx.HTTPError:
        raise HTTPException(
            502,
            "Cloudinary could not deliver the uploaded document.",
        ) from None
    except EmbeddingError:
        raise HTTPException(
            502,
            "The embedding provider request failed; check connectivity and try again.",
        ) from None
    with connection() as conn:
        updated = conn.execute(
            "SELECT status FROM documents WHERE id=%s AND tenant_id=%s",
            (body.document_id, current_principal.tenant),
        ).fetchone()
    if not updated:
        raise RuntimeError("Document disappeared after ingestion.")
    return {"status": updated["status"]}



@app.get("/api/documents")
def documents(
    current_principal: Principal = Depends(principal),
) -> dict[str, list[dict[str, object]]]:
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, status, current_version, created_at, allowed_groups
            FROM documents
            WHERE tenant_id=%s
              AND (allowed_groups && %s::text[] OR owner_sub=%s)
            ORDER BY created_at DESC
            LIMIT 100
            """,
            (
                current_principal.tenant,
                list(current_principal.groups),
                current_principal.subject,
            ),
        ).fetchall()
    return {"documents": rows}



@app.post("/api/chat")
def ask(
    body: Ask,
    current_principal: Principal = Depends(principal),
) -> dict[str, object]:
    reason = classify_input(body.question)
    if reason:
        with connection() as conn:
            audit(
                conn,
                current_principal.subject,
                current_principal.tenant,
                "guardrail_input_blocked",
                {"reason": reason},
            )
        raise HTTPException(
            400,
            f"Input guardrail blocked this request ({reason}).",
        )

    question = check_input(body.question)
    if settings().HITL_ENABLED and any(
        keyword in question.lower() for keyword in APPROVAL_KEYWORDS
    ):
        with connection() as conn:
            approval = conn.execute(
                """
                INSERT INTO approvals (tenant_id, requester, question, status)
                VALUES (%s, %s, %s, 'pending')
                RETURNING id
                """,
                (
                    current_principal.tenant,
                    current_principal.subject,
                    question,
                ),
            ).fetchone()
            audit(
                conn,
                current_principal.subject,
                current_principal.tenant,
                "approval_requested",
                {"id": str(approval["id"])},
            )
        return {
            "answer": (
                "This request requires administrator approval before any action."
            ),
            "sources": [],
            "status": "pending_approval",
            "approval_id": str(approval["id"]),
        }

    conversation_id = body.conversation_id or uuid.uuid4()
    previous_messages = history(current_principal.tenant, conversation_id)
    result = chat(current_principal, question, previous_messages)
    response = result.get("answer")
    if not isinstance(response, str):
        raise RuntimeError("RAG graph returned an invalid answer.")
    save_turn(
        current_principal.tenant,
        conversation_id,
        question,
        response,
    )
    if response == BLOCKED_OUTPUT:
        with connection() as conn:
            audit(
                conn,
                current_principal.subject,
                current_principal.tenant,
                "guardrail_output_blocked",
                {"conversation_id": str(conversation_id)},
            )
        result["status"] = "guardrail_blocked"
        result["sources"] = []

    return {**result, "conversation_id": str(conversation_id)}


@app.get("/api/conversations/{conversation_id}/messages")
def conversation_messages(
    conversation_id: UUID,
    current_principal: Principal = Depends(principal),
) -> dict[str, object]:
    return {
        "conversation_id": str(conversation_id),
        "messages": list_messages(current_principal.tenant, conversation_id),
    }


@app.post("/api/feedback")
def feedback(
    body: Feedback,
    current_principal: Principal = Depends(principal),
) -> dict[str, bool]:
    with connection() as conn:
        conn.execute(
            """
            INSERT INTO feedback (tenant_id, actor, rating, note)
            VALUES (%s, %s, %s, %s)
            """,
            (
                current_principal.tenant,
                current_principal.subject,
                body.rating,
                body.note,
            ),
        )
    return {"saved": True}


@app.get("/api/admin/metrics")
def metrics(
    current_principal: Principal = Depends(principal),
) -> dict[str, list[dict[str, object]]]:
    with connection() as conn:
        document_rows = conn.execute(
            """
            SELECT status, count(*) AS total
            FROM documents
            WHERE tenant_id=%s
            GROUP BY status
            """,
            (current_principal.tenant,),
        ).fetchall()
        feedback_rows = conn.execute(
            """
            SELECT rating, count(*) AS total
            FROM feedback
            WHERE tenant_id=%s
            GROUP BY rating
            """,
            (current_principal.tenant,),
        ).fetchall()
    return {"documents": document_rows, "feedback": feedback_rows}


@app.get("/api/approvals")
def list_approvals(
    current_principal: Principal = Depends(principal),
) -> dict[str, list[dict[str, object]]]:
    if not current_principal.admin:
        raise HTTPException(403, "Admin only.")
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT id, requester, question, status, reviewer, created_at, reviewed_at
            FROM approvals
            WHERE tenant_id=%s
            ORDER BY created_at DESC
            LIMIT 100
            """,
            (current_principal.tenant,),
        ).fetchall()
    return {"approvals": rows}


@app.post("/api/approvals/{approval_id}/decision")
def decide(
    approval_id: UUID,
    body: ApprovalDecision,
    current_principal: Principal = Depends(principal),
) -> dict[str, bool | str]:
    if not current_principal.admin:
        raise HTTPException(403, "Admin only.")
    with connection() as conn:
        row = conn.execute(
            """
            UPDATE approvals
            SET status=%s, reviewer=%s, reviewed_at=now()
            WHERE id=%s AND tenant_id=%s AND status='pending'
            RETURNING id
            """,
            (
                "approved" if body.approve else "rejected",
                current_principal.subject,
                approval_id,
                current_principal.tenant,
            ),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Pending approval not found.")
        audit(
            conn,
            current_principal.subject,
            current_principal.tenant,
            "approval_decided",
            {"id": str(approval_id), "approved": body.approve},
        )
    return {
        "status": "approved" if body.approve else "rejected",
        "executed": False,
    }


@app.get("/api/admin/guardrails")
def guardrail_metrics(
    current_principal: Principal = Depends(principal),
) -> dict[str, object]:
    if not current_principal.admin:
        raise HTTPException(403, "Admin only.")
    with connection() as conn:
        rows = conn.execute(
            """
            SELECT action, count(*) AS total
            FROM audit_events
            WHERE tenant_id=%s
              AND action IN ('guardrail_input_blocked', 'guardrail_output_blocked')
            GROUP BY action
            ORDER BY action
            """,
            (current_principal.tenant,),
        ).fetchall()
    return {
        "events": rows,
        "mode": "deterministic_demo",
        "managed_guardrails": False,
    }


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)