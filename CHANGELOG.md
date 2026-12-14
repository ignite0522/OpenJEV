# Changelog

All notable changes to OpenJEV are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses semantic versioning.

## [0.1.0] — 2026-12-11

First engineering-grade cut: a complete, testable, deployable decision service and tool gateway.

### Added
- **Data contracts** (`openjev.schemas`): Authorization / Context / Action / Risk / Decision as
  Pydantic v2 models, with JSON Schema export, a stable `live_state` projection and request
  fingerprinting. Four decision labels: `ALLOW / BLOCK / REQUIRE_APPROVAL / NEED_CONTEXT`.
- **Deterministic rule engine** (`openjev.rules`): excluded assets, out-of-scope targets,
  forbidden actions, time windows, rate/concurrency budgets and upstream-hook bypass —
  short-circuits before the model, with CIDR / wildcard / exact asset matching.
- **Policy layer** (`openjev.policy`): candidate sets per approval mode, label folding
  (`block` / `allow_audit` / `risk_tiered`), risk priors, probability normalisation.
- **Pluggable backends** (`openjev.model`): dependency-free `StubBackend`, in-process
  `KevBackend` (pointer-head checkpoint), and `HTTPBackend` for a remote `/v1/systemone`
  endpoint — behind an explicit `BackendSpec` registry with lazy engine imports.
- **Decision service** (`openjev.service`, FastAPI): native `/v1/decision`, Jev/TypeSafe
  `/v1/systemone`, plus `/v1/schema`, `/v1/policy`, `/v1/models`, `/healthz`, `/metrics`,
  and gateway routes. Optional bearer-token auth.
- **Tool gateway** (`openjev.gateway`): enforcement point with rules → model → fold, manual
  approvals with TTL, shadow mode, fail-open/closed, and a hash-chained audit log.
- **Append-only audit log** (`openjev.audit`): per-line hash chaining with tamper/deletion
  detection via `verify()`.
- **Typed SDK** (`openjev.sdk`): httpx client with bounded retries, returning parsed models.
- **Synthetic data generator** (`openjev.datagen`) and **offline evaluation**
  (`openjev.evaluate`): FAR / FBR / ECE / Brier over labelled Kev-format JSONL.
- **CLI** (`openjev`): `serve`, `backends`, `schema`, `policy`, `decide`, `gateway`,
  `datagen`, `evaluate`, `audit`, `version`.
- **Ops**: Dockerfile (CPU/stub default, `--build-arg EXTRAS=model`), docker-compose,
  Makefile, GitHub Actions CI (ruff + mypy + pytest + build).
- **Tests**: 103 unit/integration tests, 91% line coverage; ruff and mypy clean.
- **Docs**: `docs/06_JevInfer借鉴评估_v1.0.md` recording the JevInfer evaluation and the two
  borrowed engineering patterns (backend registry, API-boundary contract validation).

### Security
- `HTTPBackend` and the SDK default `trust_env=False` so a globally-set SOCKS/HTTP proxy
  cannot crash an intranet client at construction; opt back in with `OPENJEV_HTTP_TRUST_ENV=1`.
- Gateway fails closed by default; the model can never pause a task or alter authorization.
