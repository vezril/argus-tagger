# Change: add-request-tracing

> Adopt the constellation request-tracing standard in Argus (Apollo is the JVM reference;
> Hephaestus is the worker-shape reference — this is its Python mirror). Argus is a pure worker:
> its boundary is **consuming a `TagJob`**, not an HTTP request. So it **adopts** the job's
> correlation id, carries it on every log line through the tagging pipeline (via a
> `contextvars.ContextVar`), and **propagates** it onward — onto its Apollo gRPC call and onto
> the `TagSuggestions` (ok *and* failed) it publishes — so an upload's auto-tag arc stays one
> trace end-to-end.

## Why

The standard: one `correlationId` stitches a logical operation across services and back, on
every log line, so a whole flow is one Loki query. It is the on-ramp to OTel
(`correlationId` ↔ `trace_id` later), not OTel itself.

Argus sits at the tail of the ingest arc — Artemis publishes a `TagJob`, Argus consumes it,
reads the sample from Apollo, runs seconds of CPU inference, and publishes `TagSuggestions`
that Artemis folds into the review queue. That is exactly the hop where correlation must not
drop: the id Artemis set on the job must ride *through* Argus and out onto the suggestions, or
the story "upload → processed → tagged → reviewed" shears into disconnected fragments at the
ML step.

Like Hephaestus (and unlike Artemis), Argus has **no HTTP ingress to mint at** — jobs arrive
over Hermes, a trusted internal hop, so it **adopts** rather than mints (minting only as a
fallback when a job carries no id — a job should always be traceable). The health endpoint is
uncorrelated infra.

## Decisions carried in from the handoff (Codex, 2026-08-25)

| Decision | Choice |
|----------|--------|
| Canonical names | From **the-lexicon shared constants** (Python constants land in the `codex` package) — never re-declared literals |
| Log field / contextvar | `correlationId` |
| gRPC metadata key | `x-correlation-id` (lower-case — required HTTP/2 casing) |
| Hermes envelope field | `correlation_id` |
| Inbound behaviour | **Adopt-first**; mint (uuid) only when the delivered id is empty |
| Context mechanism | `contextvars.ContextVar` — propagates across `await` naturally; no plumbing through signatures |
| Log injection | a `logging.Filter` stamps `correlationId` on every record |

## What Changes

- **request-tracing** (new):
  - **Adopt at the consume boundary.** On consuming a `TagJob`, adopt the delivery's
    `correlation_id` (the Lexicon envelope field on the Hermes `Message`) into the
    correlation ContextVar for the entire job; mint only if empty.
  - **Carry through the pipeline.** Every log line while the job runs bears the id — through
    sample fetch, both models' inference, merge, and publish. INFO on job receipt and
    completion (`postId`, outcome `ok|failed|nacked`, duration). Verbosity env-configurable
    without a rebuild (`LOG_LEVEL` root + `LOG_LEVEL_ARGUS` — fleet names, not `ARGUS_*`).
    **No sensitive data** (no image bytes, payloads, or tokens), even at DEBUG.
  - **Propagate downstream.** `x-correlation-id` metadata on the outbound **Apollo gRPC**
    `GetObject` call (a client interceptor on the channel — the clean seam), and
    `correlation_id` set on **every** published result — `TagSuggestions` with `status: ok`
    **and** `status: failed` (the error path is what an operator chases).
- **structured-logging** (new — Argus logs plaintext `basicConfig` today): JSON log lines
  matching the constellation field schema (`service = argus`), with `correlationId` as a
  first-class field, so Loki queries resolve identically across the fleet.

Implementation (Python — the worker shape in contextvars instead of MDC):

- `argus/tracing.py`: the ContextVar, adopt/mint helper, the logging Filter, and a JSON
  formatter (stdlib `logging` — no new runtime deps); names imported from the Lexicon's
  `codex` constants package.
- Consume seam (`consumer._handle`): set the ContextVar from the delivered message before
  parsing; clear/reset per message (no leak across jobs in the loop).
- `hermes.py`: `PulledMessage` gains `correlation_id` (read from the REST pull response);
  `publish()` sends `correlation_id` in the REST publish body.
- `apollo.py`: a `grpc` client interceptor attaches `x-correlation-id` from the ContextVar.

## Impact

- Affected specs: `request-tracing` **ADDED**; `structured-logging` **ADDED**.
- **Depends on (blocking, in order):**
  1. **the-lexicon `add-request-tracing`** (proposed, not yet applied): the `correlation_id`
     envelope field + the shared name constants **published as an installable Python package**
     (the `codex` package). Argus pins that release.
  2. **HermesMQ's keystone change** must carry `correlation_id` on its **REST surface** —
     `PulledMessageJson` (pull response) and `PublishRequest` (publish body) — not only the
     Scala client/gRPC path. Argus is the only REST-speaking consumer; if the field rides
     gRPC-only, Argus never sees it. (Flagged to Codex.)
  3. Upstream value: Artemis must set `correlation_id` on the `TagJob` it publishes (its own
     tracing change) — until then Argus's mint-fallback fills the gap and the trace simply
     begins at Argus.
- No change to consume/ack/idempotency/threshold/merge behaviour — tracing rides the existing
  seams. Stub mode (`ARGUS_STUB_MODELS=1`, currently deployed) traces identically minus the
  Apollo hop, so the live stub deploy verifies adopt→carry→publish as soon as the broker
  carries the field.
- Out of scope: OTel spans/backend; changing pipeline or consumer behaviour; any HTTP request
  boundary (health/readiness probes stay uncorrelated); tracing the weights-fetch job.
