"""Apollo reader — stream assembly (grpc-free) + gRPC error mapping (needs grpcio).

`collect_payload` is duck-typed over the GetObjectResponse oneof, so the framing
logic tests run in the core-only CI; the RpcError-mapping tests importorskip
grpcio and run wherever the `grpc` extra is installed.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from argus.apollo import GrpcSampleReader, collect_payload
from argus.contract import SampleRef
from argus.errors import PermanentFailure, TransientFailure


@dataclass
class FakeResponse:
    """Mimics the generated GetObjectResponse oneof surface."""

    kind: str
    chunk: bytes = b""

    def WhichOneof(self, name: str) -> str:  # noqa: N802 - protobuf API shape
        assert name == "payload"
        return self.kind


def test_collect_payload_header_then_chunks() -> None:
    stream = [
        FakeResponse("header"),
        FakeResponse("chunk", b"abc"),
        FakeResponse("chunk", b"def"),
    ]
    assert collect_payload(iter(stream)) == b"abcdef"


def test_collect_payload_header_only_is_empty_object() -> None:
    assert collect_payload(iter([FakeResponse("header")])) == b""


def test_collect_payload_missing_header_is_permanent() -> None:
    with pytest.raises(PermanentFailure):
        collect_payload(iter([FakeResponse("chunk", b"abc")]))


def test_collect_payload_empty_stream_is_permanent() -> None:
    with pytest.raises(PermanentFailure):
        collect_payload(iter([]))


# ---- gRPC-dependent: error mapping through a fake stub ----------------------


class _FakeRpcError(Exception):
    """Constructed as a grpc.RpcError subclass inside the tests below."""


def _reader_with_failing_stub(code_name: str) -> GrpcSampleReader:
    grpc = pytest.importorskip("grpc")

    class Err(grpc.RpcError):
        def code(self):  # noqa: ANN202
            return getattr(grpc.StatusCode, code_name)

        def details(self):  # noqa: ANN202
            return "boom"

    class FakeStub:
        def GetObject(self, request, timeout):  # noqa: N802, ANN001, ANN202
            raise Err()

    reader = GrpcSampleReader("localhost:1", deadline_seconds=1.0)
    reader._stub = FakeStub()
    return reader


def test_not_found_maps_to_permanent() -> None:
    reader = _reader_with_failing_stub("NOT_FOUND")
    with pytest.raises(PermanentFailure):
        reader.read(SampleRef("samples", "p1/s.png"))


def test_unavailable_maps_to_transient() -> None:
    reader = _reader_with_failing_stub("UNAVAILABLE")
    with pytest.raises(TransientFailure):
        reader.read(SampleRef("samples", "p1/s.png"))


def test_deadline_maps_to_transient() -> None:
    reader = _reader_with_failing_stub("DEADLINE_EXCEEDED")
    with pytest.raises(TransientFailure):
        reader.read(SampleRef("samples", "p1/s.png"))


def test_vendored_stubs_import() -> None:
    pytest.importorskip("grpc")
    from apollostorage.grpc import object_api_pb2, object_api_pb2_grpc

    request = object_api_pb2.GetObjectRequest(bucket="b", object="o")
    assert request.bucket == "b"
    assert hasattr(object_api_pb2_grpc, "ObjectApiStub")
