# TeamFund Management System

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![SQLAlchemy 2](https://img.shields.io/badge/SQLAlchemy-2-AC162C)
![MySQL 8.4](https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white)
![Alembic 0014](https://img.shields.io/badge/Alembic-0014-334155)

**TeamFund is a web application for managing a shared INR fund.** Members can trace their contributions from monthly dues to verified receipts. Administrators can reconcile collections, record expenses and explain how each transaction changed the fund balance.

[Architecture](#architecture) · [Local preview](#local-preview) · [QA evidence](#qa-evidence) · [Development guide](DEVELOPMENT.md) · [Release gates](#release-gates)

> **Local development · Release blocked**
> Use synthetic data only. Payment simulations and loan workflows are available for evaluation. Live lending, scheduled processing and public deployment remain outside the approved scope.

## The problem

A single payment can cover several months, arrive late or include an advance. A spreadsheet that records only the payment date makes it hard to answer three different questions. Which months are settled? When did the money arrive? How much can the team spend?

TeamFund keeps the obligation month, receipt date and ledger impact separate. For example, a February receipt can settle January dues and reserve the remainder for a future month. January's register reflects the allocation, the receipt retains its February date and the reserved advance stays out of available funds.

## Workspaces

| Members | Administrators |
| --- | --- |
| Review personal dues, receipts, advances and annual statements. | Approve accounts, review submissions and reconcile receipts. |
| Select outstanding months in TeamPay and track payment history. | Record cash, review expenses and inspect journal debits and credits. |
| Manage profile sharing and search the permission-filtered directory. | Manage contribution policy, future rates and delegated access according to role. |
| Follow notifications, open private support threads and review replies. | Respond to member queries and review scoped reports. |
| Explore simulated borrowing, voting and repayment. | Review sandbox decisions subject to borrower restrictions. |

Primary administrators can switch between personal and administrative workspaces. Primary-only functions include confirming historical records and managing donations and other income. Register access can be delegated separately.

## Financial controls

- **Contributions** — Monthly cycles create obligations at the applicable rate. Verified allocations support partial payments and payments across months.
- **Double-entry accounting** — The [ledger](app/modules/finance/ledger.py) checks that each journal has at least two lines and signed amounts sum to zero. Posting locks and unique source keys protect against concurrent retries. Corrections use audited reversals.
- **Reconciliation** — A payment claim alone creates no verified receipt. Cash and bank activity, expenses, donations and other income feed the fund accounts. Available funds exclude reserved advances.
- **Historical records** — Membership periods determine eligibility. Historical loan receipts link to disbursements, with unresolved allocations kept for reconciliation. Historical records are separate from simulated lending.
- **Reporting** — Annual registers and scoped PDF and XLSX exports let reviewers compare monthly obligations with receipts and ledger totals.

**Sandbox boundary.** Loan decisions, disbursements and repayments use simulated funds. Legacy payment simulations do not contact a payment network. A separately authorized direct UPI flow can initiate real transfers through an external app. Keep it disabled during evaluation. No live settlement or delivery is claimed.

## Architecture

TeamFund runs as a **modular monolith**. The [FastAPI factory](app/factory.py) configures the application and database lifecycle. The [web layer](app/modules/identity/web.py) serves templates and static assets. Domain modules share a database and transaction boundaries within the application.

```mermaid
flowchart TB
    Browser["Member or administrator browser"]
    subgraph App["TeamFund · FastAPI application"]
        Web["HTTP routes · Jinja2 · static assets"]
        Auth["Identity · sessions · workspace checks"]
        Members["Members · privacy · queries"]
        Dues["Contributions · rates · obligations"]
        Finance["Finance · TeamPay · ledger"]
        Ops["Operations · history · reports"]
        DB["SQLAlchemy 2 sessions · PyMySQL"]
        Web --> Auth
        Auth --> Members
        Auth --> Dues
        Auth --> Finance
        Auth --> Ops
        Auth --> DB
        Members --> DB
        Dues --> DB
        Finance --> DB
        Ops --> Finance
        Ops --> DB
    end
    Browser <-->|HTTP on loopback| Web
    DB -->|Pinned TLS in local profile| SQL[("MySQL 8.4")]
    Migrations["Alembic migrations"] -.->|Schema changes only| SQL
```

The diagram shows the provisioned local application. The database-free preview skips engine setup. Scheduling uses a separate, opt-in process and is unnecessary for the preview.

### Technology stack

| Layer | Implementation |
| --- | --- |
| Application | Python 3.12, FastAPI, Uvicorn, Pydantic |
| Interface | Server-rendered Jinja2, CSS, JavaScript, Chart.js |
| Persistence | MySQL 8.4, SQLAlchemy 2, PyMySQL, Alembic |
| Verification | pytest, opt-in MySQL integration tests, synthetic Edge layout checks |
| Deployment preparation | Docker Compose and Nginx configuration pending Linux rehearsal |

### Database design

The latest checked-in [migration](migrations/versions/0014_queries.py) advances `0013` to **`0014`**. The December QA report records both dedicated development and test schemas at this revision.

| Domain | Data model |
| --- | --- |
| Identity and access | Users, administrator seats, sessions and per-field sharing rules determine access. |
| Collections | Rates and cycles establish obligations. Verified allocations connect receipts to the months they settle. |
| Finance | Journals group signed journal lines. Orders, loan requests and ballots retain workflow state. |
| Historical records | Import batches, membership periods and historical entries preserve source context for review. |
| Private support | Revision `0014` adds `member_queries`, immutable `query_messages` and per-reader positions in `query_reads`. |

Monetary values use **integer paise**. The application uses UTC instants and Asia/Kolkata business dates. See the [schema reference](DATABASE_SCHEMA.md) for constraints, views and stored procedures.

### Authentication and security

- Argon2id password hashing, expiring single-use verification and reset codes, request throttling and administrator approval.
- Secure cookies, session rotation and revocation, CSRF checks and password confirmation for sensitive actions such as reversals.
- Server-side role, ownership and sharing checks scope member views and downloads. Personal statements and team-wide exports have different permissions.
- The Windows profile protects local secrets with DPAPI and verifies the MySQL certificate and endpoint. Session-aware database routines restrict historical operations.

## QA evidence

The [29 December 2026 QA report](QA_REPORT.md) records the following local results. The counts measure different things and should be read separately.

| Check | Recorded result | Scope |
| --- | --- | --- |
| Full pytest regression | **219 passed**, zero failed or skipped | Includes 25 opt-in MySQL cases. One Starlette deprecation warning remained. |
| Headless Edge | **720 layout samples passed** | 45 synthetic views × 8 widths × 2 themes. No authenticated production browser session. |
| HTTP routing | 145 role/link combinations checked | 41 distinct form destinations matched POST routes. Some forms were checked only for route presence. |
| Recovery | Isolated Windows restore passed | Selected counts and signed account totals matched. Journal balance checks passed. |

[Later focused checks](PROGRESS.md) covered historical forms, linked receipts, reversals and restricted Windows database recovery. The 219-case result predates those follow-ups. No later full regression is documented. The checks leave production recovery, independent security review and full accessibility assessment open.

## Local preview

Use Windows x64 and PowerShell from the repository root. A database-free preview lets you inspect the public interface and API documentation. Account workflows require an authorized, provisioned instance.

**1. Prepare an isolated environment.** Only with installation approval, use the tested 64-bit CPython 3.12.16 interpreter. Verify the version before creating a new environment. Skip setup if a matching environment with the pinned dependencies already exists.

```powershell
py -3.12 --version
py -3.12 -m venv .venv-312
.\.venv-312\Scripts\python.exe -I -m pip --isolated --disable-pip-version-check --no-cache-dir install --index-url https://pypi.org/simple --only-binary=:all: --require-hashes -r requirements-dev.txt
.\.venv-312\Scripts\python.exe -I -m pip --isolated check
```

**2. Start the preview.** Use a clean shell without database or integration settings. The preview needs no credential files.

```powershell
$env:DB_ENABLED = "false"
.\.venv-312\Scripts\python.exe -E -s -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [TeamFund](http://127.0.0.1:8000/), [API docs](http://127.0.0.1:8000/docs) or [health](http://127.0.0.1:8000/health). With the database disabled, [readiness](http://127.0.0.1:8000/ready) returns HTTP 503 by design. Stop with Ctrl+C.

For an already provisioned TeamFund MySQL 8.4 instance on loopback port `3307`, follow the [secure launcher instructions](DEVELOPMENT.md#start-the-provisioned-application) in a separate shell. Leave legacy MySQL80 provisioning, external mail, schedulers and payment activation untouched.

## Screenshot gallery

Captured in dark mode at 1440 × 900 using isolated, in-memory test fixtures. All figures and identities are synthetic. Select any screenshot to view it at full size.

| Landing page | Login |
| --- | --- |
| [![Welcome page with account creation and sign-in options](docs/screenshots/landing-page.png)](docs/screenshots/landing-page.png) | [![Empty sign-in form](docs/screenshots/login.png)](docs/screenshots/login.png) |
| **Administrator dashboard** | **Member dashboard** |
| [![Administrator overview with team totals and review controls](docs/screenshots/administrator-dashboard.png)](docs/screenshots/administrator-dashboard.png) | [![Member overview with personal navigation and payment shortcuts](docs/screenshots/member-dashboard.png)](docs/screenshots/member-dashboard.png) |
| **Contribution management** | **TeamPay** |
| [![Collection policy and monthly contribution settings](docs/screenshots/contribution-management.png)](docs/screenshots/contribution-management.png) | [![Payment options with no receiver configured](docs/screenshots/teampay.png)](docs/screenshots/teampay.png) |
| **Financial ledger** | **Reports** |
| [![Fund Transactions account summaries and transaction history](docs/screenshots/financial-ledger.png)](docs/screenshots/financial-ledger.png) | [![Reporting period filters and contribution trend chart](docs/screenshots/reports.png)](docs/screenshots/reports.png) |

## Release gates

**Public deployment remains blocked.** The [deployment runbook](deploy/README.md) describes a proposed private rehearsal. The remaining work includes the following.

1. Build and verify the pinned Linux images, MySQL version, HTTPS ingress and certificate renewal in isolation.
2. Verify least-privilege grants, routine definers, restricted backups and restore on Linux. Selected Windows checks cover only part of this matrix.
3. Rehearse recovery of encrypted evidence, keys and persistent sessions. Resolve Windows-bound data migration and verify external mail and worker behavior under separate authorization.
4. Complete interaction, accessibility and security reviews, then obtain owner approval before release.

## Repository guide

```text
app/
  core/         Settings and environment validation
  db/           Engine, metadata and database base classes
  modules/      audit, contributions, finance, identity, members, operations
  templates/    Server-rendered pages
  static/       Styles, scripts and browser assets
migrations/     Alembic environment and versioned revisions
tests/          Automated checks and fixtures
tools/          Local launchers and operator utilities
deploy/         Private deployment and recovery preparation
```

| For readers exploring… | Documentation |
| --- | --- |
| Design and business rules | [Requirements](REQUIREMENTS.md) · [Architecture](ARCHITECTURE.md) · [Database schema](DATABASE_SCHEMA.md) |
| Development and operations | [Development guide](DEVELOPMENT.md) · [Local MySQL notes](MYSQL_LOCAL.md) · [Deployment runbook](deploy/README.md) |
| Delivery and verification | [QA report](QA_REPORT.md) · [Progress log](PROGRESS.md) · [Roadmap](ROADMAP.md) · [Contributor instructions](AGENTS.md) |
