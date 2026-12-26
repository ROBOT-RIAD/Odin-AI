# Odin AI

## Project Overview

Odin AI is a document-grounded knowledge assistant. It ingests approved workspace files, retrieves relevant passages, and answers questions with citations to the source documents. The application includes a FastAPI backend, a browser-based workspace, PostgreSQL persistence, Pinecone vector search, and a LangGraph retrieval workflow.

> **Demo deployment:** Authentication is not configured. Do not expose this demo publicly or use it for sensitive data until proper authentication, authorization, and production security controls are in place.

## Key Features

- **Document library:** Upload PDF, DOCX, TXT, and Markdown files (10 MB maximum by default). Documents are stored in Cloudinary, parsed into overlapping text chunks, embedded, and indexed in Pinecone. Scanned PDFs require OCR, which is not included.
- **Grounded chat:** Questions are checked by input guardrails, embedded, and matched against authorized document passages. Responses use retrieved evidence and show source title, page, and excerpt. If no relevant authorized evidence is found, the assistant says so.
- **Access-aware retrieval:** Vector records include tenant, owner, and group metadata. Queries are scoped to a tenant namespace and filtered to documents allowed for the current demo principal.
- **Conversation memory:** Chat turns are stored in PostgreSQL and recent context is used for follow-up questions.
- **Guardrails and audit:** Deterministic input checks, sensitive-output checks, upload/approval audit events, and guardrail metrics are available.
- **Approval queue:** Optional (`HITL_ENABLED=true`) approval records can be reviewed in the UI. Approving or rejecting records a decision only; no external action is executed.
- **Workspace UI:** Chat, document library, approvals, feedback, and operational metrics are available in the browser.
- **Optional observability:** Rius tracing can be enabled with an API key or disabled with `RIUS_DISABLED=true`.
- **Containerized deployment:** Docker Compose runs the application and PostgreSQL; GitHub Actions tests, builds, publishes, and deploys the image on pushes to `main`.

## Architecture

```mermaid
flowchart LR
    Browser[Browser workspace]
    Nginx[Host Nginx reverse proxy]
    API[FastAPI app<br/>UI, API, LangGraph, ingestion]
    PG[(PostgreSQL<br/>documents, chat, audit, approvals)]
    Cloudinary[(Cloudinary<br/>uploaded files)]
    Pinecone[(Pinecone<br/>tenant vector namespaces)]
    Gemini[Google Gemini<br/>embeddings]
    Groq[Groq<br/>chat model]
    Rius[Rius observability<br/>optional]

    Browser -->|HTTP / HTTPS| Nginx
    Nginx -->|127.0.0.1:8000| API
    API --> PG
    API -->|upload / download| Cloudinary
    API -->|upsert / query vectors| Pinecone
    API -->|embedding requests| Gemini
    API -->|evidence-grounded prompt| Groq
    API -. traces .-> Rius
```

### Request flows

1. **Upload:** The browser sends a supported file to FastAPI. The app validates it, stores it in Cloudinary, extracts text, chunks and embeds it, writes vectors to Pinecone, and updates document status and audit data in PostgreSQL. Ingestion currently runs as part of the API request; there is no separate worker service.
2. **Chat:** The API checks the question, loads recent conversation history, embeds the query, and searches the tenant's Pinecone namespace using owner/group filters. LangGraph routes matching evidence to the answer model and output guardrail; the answer, citations, and conversation turn are returned and persisted.
3. **Deployment:** Nginx forwards public traffic to the app bound to the host loopback interface. The app and PostgreSQL communicate over a private Docker Compose network; PostgreSQL data is kept in a named volume.

## Quick Start

### Prerequisites

- Docker Engine with the Docker Compose plugin
- API credentials for Cloudinary, Google Gemini, Groq, and Pinecone

### Configure and start

1. Clone the repository and enter its root directory:

   ```sh
   git clone https://github.com/ROBOT-RIAD/Odin-AI.git
   cd Odin-AI
   ```

2. Create a `.env` file in the repository root. Add the following values and replace placeholders with real credentials:

   ```dotenv
   DB_NAME=odin
   DB_USER=odin
   DB_PASSWORD=replace-with-a-strong-password
   DB_PORT=5432

   CLOUDINARY_CLOUD_NAME=replace-me
   CLOUDINARY_API_KEY=replace-me
   CLOUDINARY_API_SECRET=replace-me

   GEMINI_API_KEY=replace-me
   GROQ_API_KEY=replace-me

   PINECONE_API_KEY=replace-me
   PINECONE_INDEX_NAME=odin-ai
   PINECONE_CLOUD=aws
   PINECONE_REGION=us-east-1
   EMBED_DIM=3072

   # Optional
   HITL_ENABLED=false
   RIUS_DISABLED=true
   ```

   Keep `.env` and all credentials out of source control. Docker Compose supplies the app container with `DB_HOST=postgres` and `DB_PORT=5432`; `DB_PORT` is also required by the application settings.

3. Build and start the services:

   ```sh
   docker compose up --build -d
   docker compose ps
   ```

4. Open the workspace at <http://127.0.0.1:8000/frontend>. API documentation is at <http://127.0.0.1:8000/api/docs>; liveness and readiness checks are at `/health/live` and `/health/ready`.

Useful commands:

```sh
docker compose logs -f app
docker compose down
```

`docker compose down` preserves the `postgres_data` volume. PostgreSQL is published only on `127.0.0.1:5432` by default; change `POSTGRES_HOST_PORT` to use a different host port. The app is published only on `127.0.0.1:8000` by default; if changing `APP_PORT`, update the host Nginx upstream accordingly. Database schema initialization runs when the app starts, and the SQL initialization script runs when PostgreSQL creates a new data volume.

## CI/CD and VPS Deployment

The workflow in `.github/workflows/cicd.yml` runs for pull requests targeting `main` and pushes to `main`.

### What the workflow does

- **Pull request:** Installs the locked Python 3.13 dependencies, runs the unit tests, initializes/verifies the schema against a disposable PostgreSQL 16 service, and builds the Docker image. It does not publish or deploy.
- **Push to `main`:** After the quality job passes, builds and pushes the image to Docker Hub with `latest` and the commit SHA as tags, then deploys that exact SHA-tagged image to the VPS over SSH.
- **VPS deployment:** Checks out the pushed commit in the cloned repository, logs in to Docker Hub, pulls the matching image, and runs `docker compose up -d --no-build --remove-orphans`.

### One-time setup

1. Create a Docker Hub repository named `odin-ai`.
2. On the VPS, install Docker Engine and the Docker Compose plugin. Clone this repository to the directory that will be used as `VPS_APP_DIR`, create its `.env` file with the production service credentials, and confirm the deploy user can run Docker Compose.
3. Configure host Nginx using [`nginx/default.conf`](nginx/default.conf). Replace `server_name` with your domain or public host. The sample listens on HTTP port 80 only; configure HTTPS/TLS separately. Its upstream expects the app on `127.0.0.1:8000`.
4. In GitHub repository Actions secrets, add:
   - `DOCKERHUB_USERNAME`
   - `DOCKERHUB_TOKEN` (a Docker Hub access token with permission to push the image and pull it from the VPS)
5. In the GitHub Actions **`production` environment** secrets, add:
   - `VPS_HOST`
   - `VPS_USER`
   - `VPS_SSH_KEY` (private key for the deploy user)
   - `VPS_HOST_FINGERPRINT` (SSH host fingerprint used to verify the VPS)
   - `VPS_APP_DIR` (absolute path to the cloned repository on the VPS)
   - `VPS_PORT` is optional; the workflow defaults to `22`.
6. Authorize the corresponding SSH public key for `VPS_USER`. If the repository is private, configure a read-only GitHub deploy key on the VPS so its `git fetch` can access the repository.
7. Open a pull request to `main` to run CI. A successful push/merge to `main` triggers image publishing and VPS deployment.

The VPS `.env` is not overwritten by deployment and must remain outside source control. The workflow pins the deployed image to the commit SHA for that run; do not rely on `latest` for the deployment itself.

## Configuration Reference

| Variable | Required | Purpose |
| --- | --- | --- |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_PORT` | Yes | PostgreSQL database connection |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | Yes | Uploaded document storage |
| `GEMINI_API_KEY` | Yes | Gemini text embeddings |
| `GROQ_API_KEY` | Yes | Groq chat model |
| `PINECONE_API_KEY` | Yes | Vector index access |
| `PINECONE_INDEX_NAME` | No | Index name; defaults to `odin-ai` |
| `PINECONE_CLOUD`, `PINECONE_REGION` | No | Index creation location; defaults to `aws` / `us-east-1` |
| `EMBED_DIM` | No | Embedding dimension; defaults to `3072`, which must match the Pinecone index |
| `MAX_UPLOAD_BYTES` | No | Upload size limit; defaults to 10 MiB |
| `HITL_ENABLED` | No | Enables recording approval requests; defaults to `false` |
| `RIUS_API_KEY`, `RIUS_SERVICE_NAME`, `RIUS_DISABLED`, `RIUS_CAPTURE_CONTENT` | No | Optional tracing configuration |

## Development and Tests

The project requires Python 3.13 or newer and uses `uv` with `uv.lock` for reproducible dependencies. With a configured `.env` and reachable PostgreSQL:

```sh
uv sync --frozen
uv run python schema/init_db.py
uv run uvicorn odin.main:app --host 127.0.0.1 --port 8000
```

Run the unit tests with the same command used in CI:

```sh
uv run python -m unittest discover -s test -p "test_*.py"
```

The frontend is served at `/frontend`. The root route (`/`) is a small API/demo landing page.
