# Copyright (c) 2026 OceanBase.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Self-contained UTF-8 context packs and validated prefix-reuse deltas."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, cast

_PACK_SCHEMA = "powercontext.context-pack.v1"
_DELTA_SCHEMA = "powercontext.context-pack-delta.v1"


class ContextPackError(ValueError):
    """An invalid context pack, delta, encoding, or chunk boundary."""


def _wire(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _validate_digest(value: object) -> None:
    if not isinstance(value, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", value) is None:
        raise ContextPackError("Invalid SHA-256 digest")  # noqa: TRY003


def _validate_items(items: tuple[bytes, ...]) -> None:
    if not isinstance(items, tuple) or any(not isinstance(item, bytes) for item in items):
        raise ContextPackError("Chunks must be a tuple of bytes")  # noqa: TRY003
    try:
        for item in items:
            item.decode("utf-8")
    except UnicodeError as error:
        raise ContextPackError("Chunks must be valid UTF-8") from error  # noqa: TRY003


def _encode(items: tuple[bytes, ...]) -> list[str]:
    return [base64.b64encode(item).decode("ascii") for item in items]


def _decode(items: object) -> tuple[bytes, ...]:
    if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
        raise ContextPackError("Encoded chunks must be an array of Base64 strings")  # noqa: TRY003
    try:
        decoded = tuple(base64.b64decode(item, validate=True) for item in cast(list[str], items))
    except (ValueError, binascii.Error) as error:
        raise ContextPackError("Invalid Base64 chunk") from error  # noqa: TRY003
    if _encode(decoded) != items:
        raise ContextPackError("Non-canonical Base64 chunk")  # noqa: TRY003
    _validate_items(decoded)
    return decoded


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContextPackError("Duplicate JSON field")  # noqa: TRY003
        result[key] = value
    return result


def _payload(data: bytes, schema: str, fields: set[str]) -> dict[str, Any]:
    try:
        payload = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, ValueError, AttributeError) as error:
        raise ContextPackError("Invalid context JSON") from error  # noqa: TRY003
    if not isinstance(payload, dict) or set(payload) != fields or payload["schema"] != schema:
        raise ContextPackError("Invalid context schema or fields")  # noqa: TRY003
    return payload


@dataclass(frozen=True, slots=True)
class ContextPack:
    items: tuple[bytes, ...]
    digest: str
    byte_count: int

    @classmethod
    def build(cls, items: tuple[bytes, ...]) -> ContextPack:
        _validate_items(items)
        payload = {"schema": _PACK_SCHEMA, "items": _encode(items)}
        digest = "sha256:" + hashlib.sha256(_wire(payload)).hexdigest()
        payload.update(digest=digest, byte_count=0)
        while (count := len(_wire(payload))) != payload["byte_count"]:
            payload["byte_count"] = count
        return cls(items, digest, count)

    @classmethod
    def from_content(cls, content: str, *, chunk_bytes: int = 512) -> ContextPack:
        if type(chunk_bytes) is not int or chunk_bytes <= 0:
            raise ContextPackError("chunk_bytes must be a positive integer")  # noqa: TRY003
        try:
            raw = content.encode("utf-8")
        except (UnicodeError, AttributeError) as error:
            raise ContextPackError("Content must be valid UTF-8 text") from error  # noqa: TRY003
        items: list[bytes] = []
        start = 0
        while start < len(raw):
            end = min(start + chunk_bytes, len(raw))
            while end < len(raw) and end > start and raw[end] & 0xC0 == 0x80:
                end -= 1
            if end == start:
                raise ContextPackError("Chunk limit cannot contain a UTF-8 character")  # noqa: TRY003
            items.append(raw[start:end])
            start = end
        return cls.build(tuple(items))

    def to_bytes(self) -> bytes:
        return _wire({
            "schema": _PACK_SCHEMA,
            "items": _encode(self.items),
            "digest": self.digest,
            "byte_count": self.byte_count,
        })

    @classmethod
    def from_bytes(cls, data: bytes) -> ContextPack:
        payload = _payload(data, _PACK_SCHEMA, {"schema", "items", "digest", "byte_count"})
        result = cls.build(_decode(payload["items"]))
        if (
            payload["digest"] != result.digest
            or type(payload["byte_count"]) is not int
            or payload["byte_count"] != result.byte_count
        ):
            raise ContextPackError("Pack digest or byte count mismatch")  # noqa: TRY003
        return result


def _validated_pack(pack: ContextPack) -> ContextPack:
    if not isinstance(pack, ContextPack):
        raise ContextPackError("Expected a full context pack")  # noqa: TRY003
    validated = ContextPack.build(pack.items)
    if pack != validated or type(pack.byte_count) is not int:
        raise ContextPackError("Pack digest or byte count mismatch")  # noqa: TRY003
    return validated


@dataclass(frozen=True, slots=True)
class ContextPackDelta:
    base_digest: str
    target_digest: str
    prefix_items: int
    appended: tuple[bytes, ...]

    def __post_init__(self) -> None:
        _validate_digest(self.base_digest)
        _validate_digest(self.target_digest)
        if type(self.prefix_items) is not int or self.prefix_items < 0:
            raise ContextPackError("prefix_items must be a non-negative integer")  # noqa: TRY003
        _validate_items(self.appended)

    @classmethod
    def between(cls, base: ContextPack, target: ContextPack) -> ContextPackDelta:
        _validated_pack(base)
        _validated_pack(target)
        prefix = 0
        for left, right in zip(base.items, target.items, strict=False):
            if left != right:
                break
            prefix += 1
        return cls(base.digest, target.digest, prefix, target.items[prefix:])

    def to_bytes(self) -> bytes:
        return _wire({
            "schema": _DELTA_SCHEMA,
            "base_digest": self.base_digest,
            "target_digest": self.target_digest,
            "prefix_items": self.prefix_items,
            "appended": _encode(self.appended),
        })

    @property
    def byte_count(self) -> int:
        return len(self.to_bytes())

    @classmethod
    def from_bytes(cls, data: bytes) -> ContextPackDelta:
        payload = _payload(data, _DELTA_SCHEMA, {"schema", "base_digest", "target_digest", "prefix_items", "appended"})
        return cls(
            payload["base_digest"], payload["target_digest"], payload["prefix_items"], _decode(payload["appended"])
        )


def apply_context_pack_delta(base: ContextPack, delta: ContextPackDelta) -> ContextPack:
    _validated_pack(base)
    if base.digest != delta.base_digest or delta.prefix_items > len(base.items):
        raise ContextPackError("Delta base digest or prefix bounds mismatch")  # noqa: TRY003
    result = ContextPack.build(base.items[: delta.prefix_items] + delta.appended)
    if result.digest != delta.target_digest:
        raise ContextPackError("Delta target digest mismatch")  # noqa: TRY003
    return result
