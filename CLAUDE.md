# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## IMPORTANT: Code Navigation Rules

Run any Python script with venv/Scripts/python.exe

The .env file is in the root directory, use dotenv and load any credentials you need from there

### NEVER ASSUME - Always Verify
- **NEVER ASSUME** a function or method exists without verifying its actual implementation
- Always trace back to where functions/methods are created or imported before using them
- When calling any function, verify:
  1. Where it's defined (file and line number)
  2. What parameters it accepts
  3. What it returns
- Use Grep or Read tools to confirm function signatures and implementations

### NEVER DUPLICATE - Always Reuse
- **NEVER CREATE** a new function/method if one already exists in the codebase
- **ALWAYS IMPORT** existing functions rather than recreating them
- Before writing new code, search for existing implementations:
  1. Use Grep to find similar function names
  2. Check if functionality already exists
  3. Import and reuse existing code
- **WHY THIS MATTERS**:
  - Prevents code duplication (DRY principle violation)
  - Avoids maintenance nightmares (bugs fixed in only one place)
  - Ensures consistency across the codebase
  - Makes the system easier to understand and debug
  - Single source of truth for each piece of functionality
- If you find yourself writing similar logic to existing code, STOP and import instead

### Database Schema Source of Truth
- **`podcast_outreach/database/schema.py`** is the CENTRAL SOURCE OF TRUTH for database structure
- Always refer to this file when:
  - Working with database tables
  - Understanding column definitions and relationships
  - Checking indexes and constraints
  - Verifying table dependencies
- Never assume database structure based on other files - always verify against schema.py

## Development Commands

### Running the Application
```bash
# Local development with virtual environment
cd podcast_outreach
python -m venv venv
source  Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
run with venv\Scripts\python.exe

# Docker development (recommended)
docker-compose up --build
```

### Code Quality
```bash
# Format code
black podcast_outreach/

# Linting
flake8 podcast_outreach/

# Type checking
mypy podcast_outreach/
```

### Testing
```bash
# Run tests
pytest

# Run with coverage
pytest --cov=podcast_outreach
```

## High-Level Architecture

### Core System Flow
The PGL system follows a linear pipeline for podcast placement automation:
1. **Client Onboarding** → Campaign creation with questionnaire data
2. **Discovery** → Automated podcast search via ListenNotes/Podscan APIs
3. **Matching** → AI scoring and vetting (0-100 scale)
4. **Pitch Generation** → Personalized pitch creation using Claude 3.5 Sonnet
5. **Review Tasks** → Admin approval workflow for quality control
6. **Outreach** → Email sending via Nylas (admin) or Instantly (client)
7. **Placement Tracking** → End-to-end campaign monitoring

### Service Layer Organization
The `podcast_outreach/services/` directory contains domain-specific business logic:
- **AI Services** (`ai/`): LLM integrations (Claude, GPT, Gemini) with usage tracking
- **Discovery** (`discovery/`): External API integration for podcast search
- **Enrichment** (`enrichment/`): Host and guest data enrichment workflows
- **Pitches** (`pitches/`): Pitch generation and mail merge with template system
- **Email** (`email/`): Thread management and monitoring for Nylas integration
- **Scheduler** (`scheduler/`): Smart sending and follow-up automation
- **Chatbot** (`chatbot/`): Agentic conversation system using LangGraph

### Database Architecture
PostgreSQL with SQLAlchemy ORM:
- **Connection pooling** via asyncpg for concurrent operations
- **Migration system** in `database/migrations/` for schema changes
- **Query modules** in `database/queries/` for complex operations
- **Core tables**: campaigns, media (podcasts), pitches, placements, review_tasks

### API Layer Structure
FastAPI routers in `api/routers/`:
- **Public endpoints**: `/auth/`, `/public/lead-magnet/`
- **Client endpoints**: `/campaigns/`, `/pitches/`, `/placements/`
- **Admin endpoints**: `/admin/`, `/admin-inbox/`, `/review-tasks/`
- **Integration endpoints**: `/nylas-webhooks/`, `/webhooks/stripe/`

### Email Provider Architecture
Dual-provider system based on subscription tier:
- **Premium clients**: Nylas with admin sending accounts
- **Basic clients**: Instantly.ai with campaign-specific accounts
- **Admin override**: Staff can send on behalf of premium clients via Nylas

### Authentication & Session Management
- Session-based auth with PostgreSQL storage
- OAuth integration for Google authentication
- Role-based access control (client, admin, staff)
- Middleware-based authentication in `api/middleware.py`

## Critical Configuration

### Required Environment Variables
Create `podcast_outreach/.env` with:
- **Database**: PGHOST, PGDATABASE, PGUSER, PGPASSWORD
- **AI APIs**: ANTHROPIC_API, OPENAI_API, GEMINI_API_KEY
- **External Services**: LISTEN_NOTES_API_KEY, PODSCANAPI, INSTANTLY_API_KEY
- **Email**: NYLAS_API_KEY, NYLAS_GRANT_ID
- **Frontend**: FRONTEND_ORIGIN (CORS configuration)
- **Session**: SESSION_SECRET_KEY

### Database Migrations
Apply migrations sequentially:
```python
# Run from project root
python -m podcast_outreach.database.migrations.run_migrations
```

### Service Dependencies
The system requires:
- PostgreSQL (Neon recommended for production)
- Redis (optional, for caching)
- External APIs: ListenNotes, Podscan, Nylas, Instantly, Stripe
- Google Cloud credentials for Drive/Sheets integration

## Key Implementation Details

### Pitch Generation Flow
1. Matches are created from discovered podcasts
2. Review tasks generated for admin approval
3. Upon approval, pitches are generated using Claude 3.5 Sonnet
4. Templates use variable substitution: `{{client_name}}`, `{{podcast_name}}`
5. Mail merge applies personalization before sending

### Vetting Score System
- Scores range from 0-100 (migrated from previous 0-10 scale)
- Automatic vetting via AI analysis of podcast descriptions
- Manual review through admin interface
- Scores influence match quality and pitch prioritization

### Task Scheduler Architecture
- Async task processing with database-backed queue
- Smart sending windows based on timezone and engagement patterns
- Automatic follow-up generation and sending
- Self-healing workflows with retry logic

### Embedding System
- Chunked text embeddings for semantic search
- **CRITICAL WORKFLOW**:
  1. Source Content → AI Summary (via MediaTranscriber.summarize_transcript)
     - Uses `transcript` if available (full episode transcription)
     - Falls back to `episode_summary` if no transcript exists
     - **NEVER** skip AI summary generation - it's essential for quality embeddings
  2. AI Summary → Embeddings (via ChunkedEmbeddingService)
  3. **NEVER** embed raw transcripts directly - always use AI summary
- AI summaries condense source content into key semantic content (400-600 words)
- Embeddings generated from **ONLY AI summary** (title + ai_episode_summary)
- Stored in `episode_embeddings` table with vector similarity search
- Used for semantic episode matching in campaign workflows
- **Two paths for AI summary generation**:
  - Episodes with transcript: Full transcription → AI summary
  - Episodes without transcript: Episode summary → AI summary

## Common Development Tasks

### Adding New API Endpoints
1. Create schema in `api/schemas/`
2. Add router in `api/routers/`
3. Implement business logic in `services/`
4. Register router in `main.py`

### Modifying Database Schema
1. Create migration file in `database/migrations/`
2. Update SQLAlchemy models in `database/schema.py`
3. Add query functions in `database/queries/`
4. Run migration script

### Integrating New AI Models
1. Add service class in `services/ai/`
2. Update tracker configuration for usage monitoring
3. Modify pitch generator in `services/pitches/generator.py`
4. Update environment variables with API keys