"""Persist and project historical Scanner reviews without creating executable tickets."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256

from trading_ig_assistant.app.projections.research_dashboard import ProposalWatchVM
from trading_ig_assistant.domain.journal import JournalEvent
from trading_ig_assistant.domain.proposal_lifecycle import proposal_scope_ref
from trading_ig_assistant.domain.proposal_scanner_audit import (
    SCANNER_DRAFT_OBSERVED,
    ObservedScannerDraft,
    read_scanner_review_audit,
    scanner_review_audit_provenance,
)


def scanner_draft_event(observation: ObservedScannerDraft) -> JournalEvent:
    audit = scanner_review_audit_provenance(observation.review)
    draft_id = observation.review.draft_id
    prepared = observation.prepared_at_utc
    expires = observation.expires_at_utc
    if (
        not audit or draft_id is None
        or prepared.utcoffset() != UTC.utcoffset(prepared)
        or expires.utcoffset() != UTC.utcoffset(expires)
        or expires <= prepared
        or not observation.instrument_id or not observation.strategy_id
    ):
        raise ValueError("Invalid Scanner draft observation")
    times = [step.at_utc for step in observation.review.steps]
    if times[0] < prepared or times != sorted(times):
        raise ValueError("Invalid Scanner draft observation timeline")
    account_ref = proposal_scope_ref(observation.environment, observation.account_ref)
    payload = {
        "prepared": prepared.isoformat(),
        "expires": expires.isoformat(),
        "strategy": observation.strategy_id,
        "review": audit[0],
    }
    encoded = json.dumps(
        (account_ref, observation.instrument_id, draft_id, payload),
        sort_keys=True,
        separators=(",", ":"),
    )
    return JournalEvent(
        event_id=f"{SCANNER_DRAFT_OBSERVED}:{sha256(encoded.encode()).hexdigest()}",
        timestamp_utc=times[-1],
        event_type=SCANNER_DRAFT_OBSERVED,
        correlation_id=draft_id,
        account_ref=account_ref,
        instrument_id=observation.instrument_id,
        payload=payload,
    )


def project_scanner_draft(event: JournalEvent) -> ProposalWatchVM | None:
    audit_payload = event.payload.get("review")
    if not isinstance(audit_payload, str):
        return None
    review = read_scanner_review_audit((audit_payload,))
    strategy = event.payload.get("strategy")
    if (
        event.event_type != SCANNER_DRAFT_OBSERVED or review is None
        or review.draft_id is None or review.draft_id != event.correlation_id
        or not event.instrument_id or not isinstance(strategy, str) or not strategy.strip()
    ):
        return None
    try:
        prepared = datetime.fromisoformat(event.payload["prepared"])
        expires = datetime.fromisoformat(event.payload["expires"])
        latest = review.steps[-1]
        if latest.at_utc != event.timestamp_utc or expires <= prepared:
            return None
        return ProposalWatchVM(
            proposal_id=event.correlation_id,
            instrument_id=event.instrument_id,
            strategy_id=strategy,
            state="previous_review",
            updated_at_utc=event.timestamp_utc,
            expires_at_utc=expires,
            reason_codes=latest.reason_codes,
            created_at_utc=prepared,
            signal_id=review.final_signal_id,
            scanner_origin=True,
            scanner_review_audit=review,
            scanner_unsubmitted=True,
        )
    except (KeyError, TypeError, ValueError):
        return None
