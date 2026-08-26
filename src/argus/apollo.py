"""Apollo sample reader (tasks 3.1–3.2).

Argus reads the **sample derivative** (~448px) for a post from Apollo. Apollo
exposes ``GetObject`` as a **server-streaming gRPC** call — one ``header``
message (:class:`ObjectMetadata`) followed by ``chunk`` messages — defined by
the constellation's shared Lexicon IDL. The generated Python stubs are vendored
at ``apollostorage.grpc`` (see ``src/apollostorage/README.md``); ``grpcio`` +
``protobuf`` come from the ``grpc`` extra, imported lazily so the core install
stays light.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from PIL import Image, UnidentifiedImageError

from argus.errors import PermanentFailure, TransientFailure

if TYPE_CHECKING:
    from argus.contract import SampleRef


@runtime_checkable
class SampleReader(Protocol):
    """Reads the raw bytes of a sample derivative referenced by a job."""

    def read(self, ref: SampleRef) -> bytes: ...


def decode_image(data: bytes) -> Image.Image:
    """Decode sample bytes into an image.

    A sample that cannot be decoded is a :class:`PermanentFailure` — retrying
    can't help, so the consumer publishes ``failed`` and acks (no wedge).
    """
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        return image
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise PermanentFailure(f"undecodable sample: {exc}") from exc


# gRPC status codes that mean "this ref can never be fetched" — retrying can't
# help, so the consumer publishes `failed` + acks. Everything else is transient
# (Apollo down/overloaded, deadline, transport) → nack for redelivery.
_PERMANENT_STATUS = frozenset({"NOT_FOUND", "INVALID_ARGUMENT", "FAILED_PRECONDITION"})


def collect_payload(responses: object) -> bytes:
    """Assemble a ``GetObject`` response stream (header, then chunks) into bytes.

    Duck-typed over the generated ``GetObjectResponse`` oneof (``WhichOneof`` +
    ``chunk``) so it is unit-testable without grpc/protobuf installed. A stream
    that never produces a header is malformed → :class:`PermanentFailure`.
    """
    saw_header = False
    chunks: list[bytes] = []
    for message in responses:  # type: ignore[attr-defined]
        kind = message.WhichOneof("payload")
        if kind == "header":
            saw_header = True
        elif kind == "chunk":
            chunks.append(message.chunk)
    if not saw_header:
        raise PermanentFailure("malformed GetObject stream: no header frame")
    return b"".join(chunks)


class GrpcSampleReader:
    """Apollo ``GetObject`` client over the vendored Lexicon stubs.

    The channel is created lazily on first read and reused (h2c plaintext, like
    the rest of the fleet's LAN v1). gRPC failures map onto Argus's failure
    taxonomy by status code.
    """

    def __init__(self, endpoint: str, *, deadline_seconds: float = 30.0) -> None:
        self._endpoint = endpoint
        self._deadline = deadline_seconds
        self._stub: object | None = None

    def _object_api(self) -> object:
        if self._stub is None:
            import grpc

            from apollostorage.grpc import object_api_pb2_grpc

            channel = grpc.insecure_channel(self._endpoint)
            # Generated, untyped surface — silenced per-call, not module-wide.
            self._stub = object_api_pb2_grpc.ObjectApiStub(channel)  # type: ignore[no-untyped-call]
        return self._stub

    def read(self, ref: SampleRef) -> bytes:
        import grpc

        from apollostorage.grpc import object_api_pb2

        stub = self._object_api()
        request = object_api_pb2.GetObjectRequest(  # type: ignore[attr-defined]
            bucket=ref.bucket, object=ref.object
        )
        try:
            return collect_payload(stub.GetObject(request, timeout=self._deadline))  # type: ignore[attr-defined]
        except grpc.RpcError as exc:
            code = exc.code().name if exc.code() is not None else "UNKNOWN"
            detail = f"Apollo GetObject {ref.bucket}/{ref.object} → {code}: {exc.details()}"
            if code in _PERMANENT_STATUS:
                raise PermanentFailure(detail) from exc
            raise TransientFailure(detail) from exc


class StubSampleReader:
    """In-memory reader for tests and ``ARGUS_STUB_MODELS`` — returns a tiny PNG,
    or raises to exercise the consumer's failure branches."""

    def __init__(self, data: bytes | None = None, *, fail: Exception | None = None) -> None:
        self._data = data if data is not None else _tiny_png()
        self._fail = fail

    def read(self, ref: SampleRef) -> bytes:  # noqa: ARG002 - stub ignores ref
        if self._fail is not None:
            raise self._fail
        return self._data


def _tiny_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (127, 127, 127)).save(buf, format="PNG")
    return buf.getvalue()


__all__ = [
    "GrpcSampleReader",
    "PermanentFailure",
    "SampleReader",
    "StubSampleReader",
    "TransientFailure",
    "decode_image",
]
