# TeamFund contributor instructions

- Read PROGRESS.md, REQUIREMENTS.md, ARCHITECTURE.md, DATABASE_SCHEMA.md and ROADMAP.md before work. Check the current branch and local changes. Preserve unrelated work, including .github and adjacent projects.
- Implement only the owner-approved phase. Stop at each gate, report changes, checks, omissions and decisions, and await approval. Keep progress, design and requirements synchronized. Never silently choose open business rules.
- Phase 1 is documentation only. Before backend work verify patched Python 3.12, a matching isolated environment and supported patched MySQL. Obtain explicit authorization for environment changes, installs, database operations, commits, pushes, deployments and external transactions. Never request passwords in chat.
- Use the modular monolith and SQLAlchemy 2 with reviewed Alembic revisions. Test schema changes on disposable MySQL with rollback or restore checks. Never experiment on live records.
- Centralize authorization and private-by-default field filtering in server queries, including exports. Validate input, escape output, redact logs and keep secrets, personal records and uploads out of version control.
- Use integer paise, aware UTC instants and Asia/Kolkata business dates. Post balanced journals atomically with locked allocations and unique source keys. Correct by audited reversal. Never trust client payment claims. Keep unapproved integrations and live lending disabled.
- Add Pytest coverage for changed behavior, denial paths, retries, concurrency and financial invariants. Verify responsive pages when relevant. Report actual checks separately from planned tests.
