# structured-logging

Argus's log lines become structured JSON matching the constellation field schema, so one Loki
query resolves identically across the fleet. (New capability — Argus logs plaintext
`basicConfig` today.)

## ADDED Requirements

### Requirement: JSON log lines in the constellation schema

Argus SHALL emit one JSON object per log line carrying the constellation's shared fields —
timestamp, level, logger, message, `service = argus`, and `correlationId` (empty outside a job
context: startup, health serving, idle polling are legitimately uncorrelated). Field names
SHALL match the fleet schema (the JVM services' logstash-encoder output) so cross-service Loki
queries need no per-service mapping. Implementation is stdlib `logging` (filter + formatter) —
no new runtime dependency.

#### Scenario: A pipeline log line is fleet-queryable JSON
- **GIVEN** a job handled under `correlationId=req-9`
- **WHEN** Argus logs an INFO line during processing
- **THEN** the line is a JSON object with `service="argus"`, `correlationId="req-9"`, level, logger, message, and timestamp — the same fields a Hephaestus line carries

#### Scenario: Edge case — uncorrelated lines are valid schema too
- **GIVEN** Argus starting up (models loading, no job in flight)
- **WHEN** it logs readiness progress
- **THEN** the lines are the same JSON shape with an empty `correlationId`, not a different format
