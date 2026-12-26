
# Odin AI

Odin AI is an end-to-end RAG application for document ingestion, retrieval, AI responses, and full-stack deployment.

## Implementation Plan

### Phase 1: Environment and Infrastructure

Set up the required infrastructure and external services.

- Configure the Python 3.13 environment with `uv`
- Set up and configure PostgreSQL
- Create the required database, user, and connection settings
- Configure environment variables in a `.env` file
- Set up Pinecone for vector storage and retrieval
- Configure an API key and create the required Pinecone index
- Prepare the VPS/server environment
- Install the system dependencies and application runtime
- Configure networking, ports, firewall rules, and process management
- Prepare the Docker build and deployment configuration

### Phase 2: AI Engineering

Implement the retrieval and AI workflow.

- Build document ingestion and text extraction
- Split documents into manageable chunks
- Generate and store embeddings
- Implement semantic search with Pinecone
- Implement RAG context assembly and prompt generation
- Generate answers using retrieved document context
- Implement conversation memory and session history
- Store chat state and application data in PostgreSQL
- Implement LangGraph workflows for agent and RAG orchestration
- Add guardrails for input validation and safe model outputs
- Add observability for logs, traces, latency, and errors
- Add HTML-based response or chat templates where required
- Test retrieval quality and response accuracy

### Phase 3: Full-Stack Application

Build the API and browser interface.

- Create the FastAPI application structure
- Implement health, authentication, chat, upload, and retrieval endpoints
- Define request and response models
- Connect API endpoints to the RAG and LangGraph workflows
- Implement server-side HTML templates
- Create responsive CSS styles
- Add JavaScript for chat interactions and API requests
- Implement file upload and document-management screens
- Add loading, error, and empty states
- Improve the application layout and user experience

### Phase 4: Integration and Testing

Validate the complete system and prepare it for release.

- Add unit tests for application services and utilities
- Add API integration tests
- Test database and Pinecone connections
- Test document ingestion and retrieval workflows
- Test memory and LangGraph state behavior
- Test guardrails and observability
- Add end-to-end browser and API test coverage
- Document environment setup and configuration
- Document API endpoints and application usage
- Add deployment instructions for the VPS
- Perform a complete end-to-end demonstration
- Review logs and resolve final bugs before release

## Run with Docker Compose

Docker Compose starts the FastAPI app and PostgreSQL on a private bridge network.
The app is published only on the host loopback interface so the VPS's host
Nginx can proxy public traffic to it. PostgreSQL data is kept in the named
`postgres_data` volume. The app reads its required API keys and service settings
from the root `.env` file; keep that file out of source control.

```powershell
docker compose up --build
```

Open the UI locally at <http://127.0.0.1:8000/frontend>, or install
`nginx/default.conf` as the VPS host Nginx site and set its `server_name` to
your domain. This sample handles HTTP only; configure HTTPS separately, and
disable the distro's default site if it conflicts on port 80.
PostgreSQL is available to host tools at `127.0.0.1:5432` by default; set
`POSTGRES_HOST_PORT` to override the host port. Containers connect to it as
`postgres:5432`. The app runs `schema/init_db.py` before starting Uvicorn; it is
safe to rerun and verifies the required tables. PostgreSQL also loads
`schema/schema.sql` when creating a brand-new data volume.

Stop the services with `docker compose down`. The database volume is preserved.

## GitHub Actions deployment

`.github/workflows/cicd.yml` runs unit tests and builds the Docker image for
pull requests and pushes to `main`. CI starts a disposable PostgreSQL 16
service with test-only credentials and verifies schema initialization; it
does not use the VPS database credentials. A successful push to `main` publishes
`docker.io/<username>/odin-ai` with both `latest` and commit-SHA tags, then
deploys that exact image to the VPS over SSH.

Before deploying, clone this repository on the VPS, configure its `.env`, and
ensure the deploy user can run Docker Compose and fetch the repository. Create
the Docker Hub repository named `odin-ai`. Add `DOCKERHUB_USERNAME` and
`DOCKERHUB_TOKEN` as repository Actions secrets. `DOCKERHUB_TOKEN` must allow
read and write access because the workflow uses it to publish the image and log
in from the VPS to pull it. Add
`VPS_HOST`, `VPS_USER`, `VPS_SSH_KEY`, `VPS_HOST_FINGERPRINT`, and `VPS_APP_DIR`
as secrets in the `production` environment. `VPS_PORT` is optional and defaults
to `22`. The SSH public key must be authorized for `VPS_USER`; for a private
repository, configure a read-only GitHub deploy key on the VPS. Never put `.env`
or private keys in the repository.
