# Design — add-request-tracing (Argus, the worker shape in Python)

Hephaestus's design, translated: MDC → `contextvars`, logstash encoder → a stdlib logging
Filter + JSON formatter, Scala gRPC Metadata → a Python client interceptor.

## One boundary in, two out — no request API

| Edge | Direction | Trust | Behaviour |
|------|-----------|-------|-----------|
| Consumed `TagJob` (Hermes REST pull) | in | trusted internal hop | **adopt** `correlation_id` off the delivery; mint (uuid4) only if empty |
| Apollo gRPC `GetObject` (sample read) | out | — | **propagate** `x-correlation-id` metadata (client interceptor) |
| Published `TagSuggestions` (ok *and* failed) | out | — | **propagate** `correlation_id` in the REST publish body |

No public request API → nothing to mint-and-ignore against (Artemis's HTTP-edge anti-injection
concern doesn't exist here). The job is the unit of work and arrives already carrying the id
Artemis minted at the true edge. Adopt is the only correct inbound behaviour; mint is a pure
fallback so no job is ever untraceable.

## contextvars is the whole propagation story

Hephaestus's crux — carrying the id across `Future`/stream hops — needed a custom
MDC-propagating ExecutionContext. Python hands us the equivalent for free:

```
   consumer._handle(message):
       token = CORRELATION_ID.set(adopt_or_mint(message.correlation_id))
       try:   … fetch sample → infer (wd + ram) → merge → publish → ack …
       finally: CORRELATION_ID.reset(token)     ← symmetric; no leak across jobs
```

`contextvars.ContextVar` survives `await` boundaries natively, so if the pipeline ever goes
async (or threads via `copy_context`), nothing changes. Today's loop is synchronous — the
set/reset discipline per message is still the contract (reset in `finally`, so a nacked or
crashed job can't bleed its id into the next pull).

Every consumer of the id reads the ContextVar — the logging Filter, the gRPC interceptor,
and the publish seam — one source of truth, zero parameters threaded through the pipeline.

## Logging: filter + JSON formatter, constellation schema

A `logging.Filter` stamps `record.correlationId` from the ContextVar (empty string outside a
job — startup/health lines are legitimately uncorrelated). A JSON formatter emits the
constellation field shape with `service=argus`, so the same Loki query that follows an id
through Artemis and Hephaestus lands on Argus lines too. Stdlib only — no structlog
dependency for a five-field schema.

Verbosity: root from `LOG_LEVEL` (default INFO), Argus's own loggers from `LOG_LEVEL_ARGUS` —
the **fleet's** env names (matching `LOG_LEVEL_HEPHAESTUS` etc.), deliberately not the
`ARGUS_*` config prefix, because operators set these fleet-wide.

**No sensitive data even at DEBUG**: log `postId`, bucket/object refs, sizes, durations,
counts, statuses — never image bytes, payload bodies, or tokens. (Suggestion *tags* are fine —
they're the service's product, not a secret.)

## Propagate: the interceptor and the publish body

- **Apollo**: a `grpc.UnaryStreamClientInterceptor` wraps the channel once at
  `GrpcSampleReader` construction and injects `("x-correlation-id", ctx)` into call metadata.
  The reader's code doesn't change — the interceptor is the seam, exactly as the standard
  prescribes for gRPC clients.
- **Hermes publish**: `HermesClient.publish()` gains the `correlation_id` field in its JSON
  body, read from the ContextVar at publish time. Because `_publish_and_ack` runs inside the
  job's context, **both** the ok and the failed `TagSuggestions` carry the id — the failure
  path is the trace an operator actually chases. A transient-failure **nack** publishes
  nothing, so there the id lives on the WARN log line (receipt/outcome logs cover it).

## Idempotency interaction (no change, worth stating)

Consumption stays idempotent per `postId`; ack still happens only after durable publish. A
redelivered job is handled under whatever id *that delivery* carries — the same journaled
message, hence the same id, so retries of one job stay one trace. Tracing adds fields; it
never touches ack, retry, or dedup logic.

## Dependency posture (why this change is capture-first)

The adopt seam reads a field that does not exist yet: the-lexicon must land the
`correlation_id` envelope + the `codex` Python constants package, and **HermesMQ must expose
the field on its REST surface** (`PulledMessageJson`, `PublishRequest`) — Argus is the only
REST consumer in the fleet, so a gRPC-only rollout would silently exclude it. Until Artemis
sets ids on `TagJob`s, the mint-fallback means traces simply *begin* at Argus — correct,
degraded gracefully, and self-healing the moment upstream lands.

## Non-goals

OTel spans/sampling/backend; changing consume/ack/pipeline behaviour; tracing health probes
or the weights-fetch job; a request API (there is none).
