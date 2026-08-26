# request-tracing

Argus adopts the correlation id off the `TagJob` it consumes, carries it on every log line
through the tagging pipeline via a `contextvars.ContextVar`, and propagates it onto its Apollo
call and published results — so an upload's auto-tag arc stays one trace through the worker.

## ADDED Requirements

### Requirement: Adopt the correlation id from the consumed job

On consuming a `TagJob`, Argus SHALL **adopt** the delivery's `correlation_id` (the Lexicon
envelope field, read from the Hermes REST pull response) as that job's correlation id, minting
one only if the delivered id is empty (a job SHALL always be traceable). The id SHALL be set in
a `contextvars.ContextVar` scoped to the job and reset when the job ends (including on failure
or nack), so no id leaks across messages. Canonical names SHALL come from the Lexicon's shared
Python constants, not re-declared literals.

#### Scenario: A job's correlation id is adopted
- **GIVEN** a `TagJob` delivered with `correlation_id = req-9`
- **WHEN** Argus begins the job
- **THEN** the job is handled under `correlationId=req-9` (adopted from the delivery, not minted)

#### Scenario: Edge case — a job with no correlation id gets one minted
- **GIVEN** a `TagJob` whose delivered `correlation_id` is empty (e.g. Artemis has not adopted the standard yet)
- **WHEN** Argus begins the job
- **THEN** it mints an id so the job is still traceable, and the trace begins at Argus

#### Scenario: Edge case — the context is reset between jobs
- **GIVEN** a job under `correlationId=req-9` that ends (acked or nacked)
- **WHEN** the consumer handles the next pulled message
- **THEN** the next job runs under its own id — `req-9` does not bleed into it

### Requirement: Carry the correlation id on every log line through the pipeline

The correlation id SHALL appear on every log line emitted while a job runs — through sample
fetch, both models' inference, merge, and publish — injected by a logging filter reading the
ContextVar. Argus SHALL emit INFO logs on job receipt and completion (`postId`, outcome
`ok|failed|nacked`, duration) bearing the id. Verbosity SHALL be configurable without a rebuild
(`LOG_LEVEL` root; `LOG_LEVEL_ARGUS` raises Argus's own loggers independently). No log line
SHALL contain image bytes, payload bodies, tokens, or secrets, even at DEBUG.

#### Scenario: A log line late in the pipeline still carries the id
- **GIVEN** a job handled under `correlationId=req-9`
- **WHEN** Argus logs after fetching the sample from Apollo, during inference
- **THEN** the log line still carries `req-9` (the ContextVar survives the pipeline's hops)

#### Scenario: Edge case — no sensitive data even at DEBUG
- **GIVEN** `LOG_LEVEL_ARGUS=DEBUG`
- **WHEN** Argus logs while processing a job
- **THEN** the lines carry the correlation id and non-sensitive fields (postId, refs, durations, counts), never image bytes, a payload body, or a token

### Requirement: Propagate the correlation id downstream, including on failure

Argus SHALL propagate the job's correlation id onto the work it triggers: `x-correlation-id`
metadata on the outbound **Apollo gRPC** `GetObject` call (via a client interceptor), and
`correlation_id` on **every** published result — `TagSuggestions` with `status: ok` **and**
`status: failed`. A transiently-failed (nacked) job publishes nothing; its WARN log line SHALL
carry the id instead. The failure paths SHALL carry the id as faithfully as the success path.

#### Scenario: The id reaches Apollo and the published suggestions
- **GIVEN** a job handled under `correlationId=req-9`
- **WHEN** Argus reads the sample from Apollo and publishes `TagSuggestions`
- **THEN** the Apollo call carries `x-correlation-id: req-9` and the published `TagSuggestions.correlation_id` is `req-9`

#### Scenario: A failed result carries the correlation id
- **GIVEN** a job under `correlationId=req-9` whose sample cannot be decoded
- **WHEN** Argus publishes `TagSuggestions{status: failed}` and acks
- **THEN** its `correlation_id` is `req-9` and the failure log line carries it — the error path is not blind

#### Scenario: Edge case — a nacked job's trace lives in the logs
- **GIVEN** a job under `correlationId=req-9` that fails transiently (Apollo unreachable)
- **WHEN** Argus nacks for redelivery without publishing
- **THEN** the WARN line records `req-9` + the outcome `nacked`, and the redelivered job continues the same trace
