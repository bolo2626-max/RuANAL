# Editorial pilot implementation contract

This document describes the local vertical slice. All seed content is synthetic.
The legacy MySQL collector remains the external source boundary. Live connectivity
must be reported separately from the demo's readiness.

## Authentication

- `GET /api/session`: `{user: {username, role}, demo_mode, csrf_token}` or 401.
- `GET /api/config`: public mode and viewing lease configuration, without credentials.
- `POST /api/login`: `{username, password}`; sets an HttpOnly SameSite=Lax cookie;
  returns the session document. In demo mode only, credentials are
  `editor / editor-demo` and `journalist / journalist-demo`.
- `POST /api/logout`: requires `X-CSRF-Token`; revokes the current session.
- `POST /api/editor/access/revoke` with `{username}`: disables the account and
  invalidates all its sessions. `POST /api/editor/access/restore` re-enables new
  sign-ins; previously revoked cookies remain invalid.
- All authenticated mutations require the session's `X-CSRF-Token` header.
- Use `fetch(..., {credentials: 'include', cache: 'no-store'})`.
- Server module `app.auth` provides `Actor(username, role, session_id)` and
  dependencies `get_actor(request)` / `require_editor(request)`.
- Demo mode is explicit: `RUANAL_DEMO_MODE=1`. Missing production credentials
  never enable a demo account. Existing raw endpoints and media require editor.

## Workflow

The app factory opens `WorkflowStore(settings)` during startup. The configured
SQLAlchemy database stores source observations, draft history, approval snapshots
and publication state separately. The SQLite configuration is the tested pilot.

- `GET /api/editor/workspace`: `{synthetic, source_status, events, candidates}`.
- `POST /api/editor/demo/import` with `{stage: 'initial' | 'late'}`: idempotent
  import through a source-adapter contract; requires demo mode and editor.
- `GET /api/editor/events/{id}`: editor event detail, raw evidence, draft and history.
- `GET /api/editor/raw/{message_id}`: original evidence, editor only.
- `POST /api/editor/candidates/{id}/decision`:
  `{status: 'confirmed'|'rejected'|'uncertain', reason, expected_version}`.
- `PUT /api/editor/events/{id}/draft`:
  `{expected_version, title, summary, delivery_class, items}`.
- `POST /api/editor/events/{id}/approve`: `{expected_version}`.
- `POST /api/editor/events/{id}/publish`: `{expected_version, idempotency_key}`.
- `POST /api/editor/events/{id}/revoke`: `{expected_version, reason}`.
- `GET /api/journalist/cards`: `{items, synthetic}`.
- `GET /api/journalist/cards/{id}`: `{card, lease}`; only allowed published snapshots.
- `POST /api/journalist/cards/{id}/lease`: `{revision}`; returns `{lease}`;
  409 on replacement, 410 on withdrawal, and no card body on denial.

Each editor event contains `id`, `title`, `location`, `event_at`, `working_version`,
`publication_status`, `published_version`, `approved_version`, `draft_status`,
`draft`, `candidates`, `messages`, `history`.
Draft: `{title, summary, delivery_class, items}`. Each comparison item contains
`id`, `question`, `relation`, `verification`, `evidence_note`, `ru`, `ua`.
Each side is an array of `{claim_id, text, source_name, published_at, chain_id}`.
Editor actions return the updated event. Workspace event summaries may omit arrays.
Candidate: `{id, event_id, message_id, status, reason, source_name, stream,
score, signals, decided_by, decided_at}`. Its score ranks retrieval proposals;
it is never a probability that a source claim is true.

Relations: `unreviewed`, `agrees`, `contradicts`, `updates`, `complements`,
`not_comparable`, `missing`. Verification: `unverified`, `verified`, `refuted`,
`insufficient`. Approval requires reviewed relations, a nonempty summary, confirmed
links, and evidence_note for verified/refuted details. It must not auto-confirm facts.
Agreement or contradiction requires at least two distinct claims; they may be
within a single stream. An empty opposite stream remains visible independently
of that relation, without inventing a counterpart.

Published `card`: `{id, revision, title, summary, location, event_at, approved_at,
approved_by, published_at, delivery_class, synthetic, items, publication_count,
chain_count, unknown_chain_count}`. Serialization allow-lists fields, omits internal claim IDs and
all raw content/media URLs. Approved editorial text is a separate field from raw.
An initial relation can be proposed, but the editor must explicitly review it.

`publication_count` counts the distinct source messages referenced in the
snapshot's comparison items. `chain_count` counts their known provenance groups;
`unknown_chain_count` counts referenced claims without a known group. These are
not a count of independent confirmations. Excluded historical messages remain
editorial evidence without increasing the current card's counters.

Every editor mutation supplies `expected_version`. A stale command receives 409.
Technical revisions use the event's working counter, so successive published
revisions need not have consecutive numbers. Reusing the same publication key
and request is a no-op, even after withdrawal; it cannot resurrect a snapshot.

`lease`: `{revision, server_time, expires_at, expires_in, renew_after}`.
Latest always means published and allowed; draft edits and late imports never
change the published snapshot. Publishing a stricter delivery class must close
old personal access. No remote-viewing infrastructure is simulated.

## Frontend

The React/Vite project implements login, editor workspace and event review,
journalist list and paired comparison cards, synthetic labels, revision gates and
withdrawal. On narrow screens both sides stack within each comparison item.
There is no source iframe or media in the journalist UI.

Content lives in React memory. Timeout, offline, pagehide and background close
and clear the view; return requires server validation. Late requests are
discarded with a view/session generation counter. No local/session storage.

## Source boundary

Both `SyntheticAdapter` and the explicitly supplied-row `LegacyRowAdapter`
implement `read_batch(stage)`. Batches contain event anchors and immutable source
observations with claims and provenance. The synthetic fixture's messages do not
carry expected event IDs; matching computes proposals from contextual features.
Gold associations live in the acceptance tests and demonstration only.

The supplied-row adapter does not open a collector connection. It preserves
original text, media and versioned identity in editor-only fields. A changed
observation needs a new source-version ID. Missing timezone is rejected unless
the adapter is given an explicit timezone; event time is not inferred from the
publication or ingestion timestamp.

Known limitations: no live import scheduler, no production extraction of event
anchors or source claims, no managed remote-view infrastructure, and no claim of
real-device or production corpus validation from the synthetic tests.
