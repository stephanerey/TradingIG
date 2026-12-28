"""Gestion DÉMO. Un accusé ne remplace jamais la relecture du carnet."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from .dealing import _restore
from .ledger import digest

_STAGE = "gestion de position"
_DONE = {"rapprochée", "rejet rapproché", "abandonnée avant émission", "lecture impossible"}


def restore_exits(desk, review_after=None):
    attempts = {}
    for row in desk.log.rows(desk.scope, stages=(_STAGE, "réexamen de gestion")):
        key = row["attempt"]
        if key in attempts:
            continue
        if row["stage"] != _STAGE:
            attempts[key] = {"status": "rapprochée"}
            continue
        state = attempts[key] = row["payload"]
        if review_after is not None and key in desk.pending and state.get("review_at"):
            review_after[key] = datetime.fromisoformat(state["review_at"])
    return {k: v for k, v in attempts.items() if v["status"] not in _DONE}


def _record(session, key, plan, state, status, reason, **extra):
    item = dict(state, status=status, reason=reason, **extra)
    if key in session.review_after:
        item["review_at"] = session.review_after[key].isoformat()
    session.log.append(session.desk.scope, session.clock(), _STAGE, plan, key, **item)
    if status in _DONE:
        session.exits.pop(key, None)
    else:
        session.exits[key] = item
    session.notice = f"{plan.market} · {reason}"


def read_failed(session, key, plan, action, exc):
    """Failure before submission. No write ambiguity, but inventory needs refreshing."""
    now = session.clock()
    session.next_sync = now
    session.desk.ready = False
    session.desk.reason = "Lecture du carnet de gestion impossible · rapprochement requis"
    session.review_after[key] = now + timedelta(seconds=30)
    _record(
        session,
        key,
        plan,
        dict(action=action.action),
        "lecture impossible",
        "Lecture de gestion impossible · aucun envoi · réexamen dans 30 s · " + type(exc).__name__,
    )


def _confirmation(session, broker, key, plan, state):
    ref = state["reference"]
    response = broker.confirmation(ref)
    if getattr(response, "deal_reference", ref) != ref or getattr(response, "epic", None) not in (
        plan.epic,
        None,
    ):
        raise ValueError("Référence de gestion différente")
    status = response.deal_status
    if status not in {"REJECTED", "ACCEPTED"}:
        return
    _record(
        session,
        key,
        plan,
        state,
        status,
        "Sortie ou resserrement "
        + ("refusé" if status == "REJECTED" else "accepté")
        + " · rapprochement requis",
    )


def submit(session, broker, pos, key, plan, action, guard):
    state = dict(
        operation=uuid4().hex,
        action=action.action,
        initial=str(pos.size),
        target=str(action.stop) if action.action == "TIGHTEN" else None,
        link=digest(pos.deal_id),
        reference="",
        definition=session.desk.pending[key]["definition"],
    )
    sent = False

    def before():
        nonlocal sent
        guard()
        _record(session, key, plan, state, "émission possible", action.reason)
        sent = True

    try:
        if action.action == "TIGHTEN":
            ref = broker.tighten_stop(pos, action.stop, before_send=before)
        else:
            ref = broker.close_position(pos, before_send=before)
        if not sent or not ref:
            sent = True
            raise ValueError("Accusé inexploitable")
        state["reference"] = ref
        _record(session, key, plan, state, "en attente", "Confirmation de gestion attendue")
        _confirmation(session, broker, key, plan, state)
    except Exception as exc:
        _record(
            session,
            key,
            plan,
            state,
            "incertaine" if sent else "abandonnée avant émission",
            ("Gestion à rapprocher" if sent else "Contrôle de gestion refusé")
            + " · "
            + type(exc).__name__,
        )
    finally:
        session.next_sync = session.clock()


def reconcile(session, broker):
    """Called after Desk.sync, including on restart and in read-only mode."""
    desk = session.desk
    for key, state in tuple(session.exits.items()):
        plan = _restore(state["definition"])
        if key not in desk.pending:
            # Desk removed the entry only after the actual closing fills were booked.
            _record(session, key, plan, state, "rapprochée", "Clôture rapprochée")
            continue
        if state["reference"] and state["status"] not in {"ACCEPTED", "REJECTED"}:
            try:
                _confirmation(session, broker, key, plan, state)
                state = session.exits[key]
            except Exception as exc:
                session.notice = "Confirmation différée · " + type(exc).__name__
                continue
        data = desk.pending[key]
        pos = next(
            (
                p
                for p in desk.positions
                if p.deal_reference == key
                and digest(p.deal_id) == state["link"]
                and p.epic == plan.epic
            ),
            None,
        )
        if (
            not pos
            or not data.get("protected")
            or data.get("link") != state["link"]
            or (
                pos.stop_level != data.get("stop")
                or pos.limit_level != plan.target
                or pos.size != Decimal(data.get("left", data["size"]))
            )
        ):
            session.notice = "Position ou protection à rapprocher · gestion suspendue"
            continue
        if state["status"] == "REJECTED":
            # Never loop on a refusal in the same inventory cycle.
            session.review_after[key] = session.clock() + timedelta(seconds=30)
            _record(
                session,
                key,
                plan,
                state,
                "rejet rapproché",
                "Refus confirmé · position protégée ouverte · réexamen dans 30 s",
            )
        elif (
            state["status"] == "ACCEPTED"
            and state["action"] == "TIGHTEN"
            and (pos.stop_level == Decimal(state["target"]))
        ):
            _record(session, key, plan, state, "rapprochée", "Resserrement vérifié chez IG")
        elif (
            state["status"] == "ACCEPTED"
            and state["action"] == "CLOSE"
            and (pos.size < Decimal(state["initial"]))
        ):
            # Desk.sync verified closed_trades and applied the actual partial fills.
            session.review_after[key] = session.clock() + timedelta(seconds=30)
            _record(
                session,
                key,
                plan,
                state,
                "rapprochée",
                "Clôture partielle rapprochée · solde sous surveillance",
            )
        else:
            session.notice = "Gestion à rapprocher · aucune réémission"


def due(session, key, plan):
    when = session.review_after.get(key)
    if not when:
        return True
    if session.clock() < when:
        return False
    session.review_after.pop(key)
    session.log.append(
        session.desk.scope,
        session.clock(),
        "réexamen de gestion",
        plan,
        key,
        reason="Nouvelle évaluation sur la position restante",
    )
    return True
