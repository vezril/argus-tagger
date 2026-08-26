# Tasks — add-request-tracing (Argus)

> **Gate: tasks 1.x are external dependencies** — do not start 2.x+ until they land.
> Until Artemis sets ids on `TagJob`s, the mint-fallback means traces begin at Argus
> (correct, gracefully degraded).

## 1. Dependencies (external — blocking)

- [ ] 1.1 the-lexicon `add-request-tracing` applied + released: `correlation_id` envelope
      field and the shared name constants published as the installable Python `codex`
      package. Pin it in `pyproject.toml` (core dep — names are needed even in stub mode).
- [ ] 1.2 HermesMQ carries `correlation_id` on the **REST surface**: pull response
      (`PulledMessageJson`) and publish body (`PublishRequest`). Verify against the deployed
      broker — Argus is the fleet's only REST consumer; a gRPC-only rollout excludes it.

## 2. Tracing primitive

- [ ] 2.1 `argus/tracing.py`: `CORRELATION_ID: ContextVar[str]`, `adopt_or_mint(delivered: str) -> str`
      (uuid4 fallback), names imported from the Lexicon constants (no literals).
- [ ] 2.2 Logging: a `logging.Filter` stamping `record.correlationId` from the ContextVar +
      a JSON formatter in the constellation schema (`service=argus`); wire into `main()`'s
      logging setup replacing `basicConfig`'s plain format. Root level from `LOG_LEVEL`,
      Argus loggers from `LOG_LEVEL_ARGUS` (fleet env names).

## 3. Adopt at the consume boundary

- [ ] 3.1 `hermes.py`: `PulledMessage` gains `correlation_id` (from the REST pull response;
      default `""` so pre-rollout brokers parse fine).
- [ ] 3.2 `consumer._handle`: `token = CORRELATION_ID.set(adopt_or_mint(...))` before parsing;
      `reset(token)` in `finally` (no leak across messages, incl. failure/nack paths).
- [ ] 3.3 INFO on job receipt + completion (`postId`, outcome `ok|failed|nacked`, duration),
      id-bearing; the transient-failure WARN carries id + `nacked`.

## 4. Propagate downstream

- [ ] 4.1 `apollo.py`: gRPC client interceptor injecting `x-correlation-id` from the
      ContextVar; wrap the channel once at `GrpcSampleReader` construction.
- [ ] 4.2 `hermes.py` publish seam: `correlation_id` in the publish JSON body, read from the
      ContextVar — rides on **both** ok and failed `TagSuggestions` via `_publish_and_ack`.

## 5. Verify (execution-grounded)

- [ ] 5.1 Trace-through test: FakeHermes delivers a job with `correlation_id=req-9` → assert
      the published result body carries `req-9` and receipt/completion log records do too
      (capture via `caplog` + the filter).
- [ ] 5.2 Mint fallback: empty delivered id → a uuid is minted, present on logs + publish.
- [ ] 5.3 Reset discipline: two sequential jobs → second job's logs/publish never carry the
      first's id; a nacked job also resets.
- [ ] 5.4 Failed path: undecodable sample → `status:failed` publish carries the id.
- [ ] 5.5 Interceptor: fake channel asserts `x-correlation-id` in call metadata
      (importorskip grpc, like the existing apollo tests).
- [ ] 5.6 Log hygiene: JSON schema fields present; no payload/bytes fields at DEBUG.
- [ ] 5.7 `openspec validate add-request-tracing --strict`.

## 6. Rollout

- [ ] 6.1 Release (v0.2.x — rides with or after the real-weights image) + chart env additions
      (`LOG_LEVEL`, `LOG_LEVEL_ARGUS`) via a small codex PR.
- [ ] 6.2 Live check with Codex: one upload traced Artemis → Argus → Artemis in a single
      Loki query on the deployed cluster (stub mode is sufficient — the loop is live today).
