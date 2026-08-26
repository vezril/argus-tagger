# apollostorage (vendored — do not edit)

Generated Python gRPC stubs for Apollo's `ObjectApi`, vendored from **the-lexicon**
(the constellation's shared IDL; one proto, Scala + Python consumers — Argus is the
intended Python client).

- Source of truth: `the-lexicon:src/main/protobuf/apollostorage/grpc/object_api.proto`
- Vendored from: `lexicon_grpc 0.1.1.dev1+g200c0717` (2026-07-09 dev build)
- Package path is preserved (`apollostorage.grpc`) because the generated code
  imports itself by that absolute path.

To update: regenerate/build in the-lexicon and re-copy `object_api_pb2*.py`, or
switch this vendoring to a released `lexicon-grpc` wheel once the-lexicon cuts one
(requested when the real-weights phase lands).
