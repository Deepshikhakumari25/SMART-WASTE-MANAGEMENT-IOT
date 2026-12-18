"""MQTT topic construction, parsing and validation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

TOPIC_PREFIX = "smartwaste/bin"
DATA_TOPIC_FILTER = f"{TOPIC_PREFIX}/+/data"
ALERT_TOPIC_FILTER = f"{TOPIC_PREFIX}/+/alert"

_BIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
_TOPIC_RE = re.compile(
    r"^smartwaste/bin/(?P<bin_id>[A-Za-z0-9][A-Za-z0-9_-]{0,31})/(?P<kind>data|alert)$"
)


@dataclass(frozen=True)
class TopicInfo:
    bin_id: str
    kind: Literal["data", "alert"]
    topic: str


def validate_bin_id(bin_id: str) -> str:
    if not _BIN_ID_RE.fullmatch(bin_id):
        raise ValueError("bin_id must match ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
    return bin_id


def data_topic(bin_id: str, prefix: str = TOPIC_PREFIX) -> str:
    return f"{prefix}/{validate_bin_id(bin_id)}/data"


def alert_topic(bin_id: str, prefix: str = TOPIC_PREFIX) -> str:
    return f"{prefix}/{validate_bin_id(bin_id)}/alert"


def parse_topic(topic: str) -> TopicInfo | None:
    """Parse ``smartwaste/bin/{bin_id}/{data|alert}``; return None if invalid."""
    if not isinstance(topic, str):
        return None
    match = _TOPIC_RE.fullmatch(topic)
    if match is None:
        return None
    kind = match.group("kind")
    assert kind in ("data", "alert")
    return TopicInfo(bin_id=match.group("bin_id"), kind=kind, topic=topic)
