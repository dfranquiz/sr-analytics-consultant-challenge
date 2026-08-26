"""Transform raw CRM records into GA4 Measurement Protocol payloads."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any


VALID_CURRENCIES = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "BRL", "MXN"}


def hash_pii(value: str) -> str:
    """Hash a PII value for Enhanced Conversions."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalize_currency(currency: str | None) -> str:
    """Normalize currency code to uppercase ISO 4217."""
    if not currency:
        return "USD"
    normalized = currency.strip().upper()
    if normalized == "US":
        return "USD"
    if normalized in VALID_CURRENCIES:
        return normalized
    return "USD"


def parse_timestamp(timestamp: str | None) -> int | None:
    """Parse an ISO timestamp into microseconds since epoch."""
    if not timestamp:
        return None
    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1_000_000)
    except (ValueError, TypeError):
        return None


def should_send(record: dict[str, Any]) -> bool:
    """Return False if the record should not be sent."""
    consent = record.get("consent", {})
    if consent.get("marketing") is False:
        return False
    return True


def transform_record(record: dict[str, Any]) -> dict[str, Any] | None:
    """Transform a single CRM record into a GA4 MP event payload.

    Returns None if the record should be skipped.
    """
    if not should_send(record):
        return None

    client_id = record.get("client_id")
    if not client_id and record.get("user_id"):
        client_id = record["user_id"]

    if not client_id:
        return None

    timestamp_micros = parse_timestamp(record.get("timestamp"))
    currency = normalize_currency(record.get("currency"))

    params: dict[str, Any] = {
        "transaction_id": record.get("transaction_id"),
        "value": record.get("value", 0),
        "currency": currency,
    }

    if record.get("campaign"):
        camp = record["campaign"]
        params["campaign"] = camp.get("name", "")
        params["source"] = camp.get("source", "")
        params["medium"] = camp.get("medium", "")

    user_data = record.get("user_data", {})
    if user_data.get("email"):
        params["em"] = hash_pii(user_data["email"])
    if user_data.get("phone"):
        params["ph"] = hash_pii(user_data["phone"])

    event: dict[str, Any] = {
        "name": record.get("event_name", "purchase"),
        "params": params,
    }

    if timestamp_micros:
        event["timestamp_micros"] = timestamp_micros

    return {
        "client_id": client_id,
        "user_id": record.get("user_id"),
        "events": [event],
    }


def deduplicate_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate records by transaction_id."""
    seen: dict[str, dict[str, Any]] = {}
    for record in records:
        txn_id = record.get("transaction_id")
        if not txn_id:
            continue
        existing = seen.get(txn_id)
        if not existing:
            seen[txn_id] = record
            continue
        existing_ts = parse_timestamp(existing.get("timestamp")) or 0
        new_ts = parse_timestamp(record.get("timestamp")) or 0
        if new_ts >= existing_ts:
            seen[txn_id] = record
    return list(seen.values())


def transform_all(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Transform and deduplicate a list of CRM records."""
    deduped = deduplicate_records(records)
    results = []
    for record in deduped:
        payload = transform_record(record)
        if payload:
            results.append(payload)
    return results
