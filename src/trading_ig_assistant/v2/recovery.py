"""Sauvegarde V1, contrôle de parité et retour vers un dossier indépendant."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from trading_ig_assistant.utils.redaction import is_secret_key

from .capital import number, timestamp
from .ledger import Ledger, backup, digest, encode, inventory, source

_DATA = Path("data") / "trading_ig_assistant.sqlite"
_REPORT = "controle.json"
_LOG = re.compile(r"[\w. -]+\.(?:log|jsonl)(?:\.\d+)?", re.IGNORECASE)


def _file_id(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _checkpoint_summary(body):
    """Le dernier état est compté une seule fois. L'ensemble reste dans l'inventaire."""
    result = defaultdict(Counter)
    for position in body.get("positions", ()):
        key = digest(encode((position["account"], position["product_id"])))
        result[key]["positions_" + position["status"]] += 1
        if position["status"] == "open" and position.get("current_stop") is not None:
            result[key]["protected"] += 1
    for order in body.get("pending_orders", ()):
        intent = order["intent"]
        key = digest(encode((intent["account"], intent["product_id"])))
        result[key]["pending_" + order["state"]] += 1
    return dict(result)


def audit(path):
    tables = inventory(path)
    totals = defaultdict(lambda: defaultdict(Decimal))
    bounds = {}
    counts = defaultdict(Counter)
    links = hashlib.sha256()
    checkpoint = {}
    with source(path) as db:
        events = db.execute(
            "SELECT account_ref,instrument_id,event_id,correlation_id,timestamp_utc,event_type,"
            "pnl_status,pnl_currency,pnl_amount FROM journal_events ORDER BY sequence"
        )
        for account, epic, ref, parent, at, kind, status, currency, amount in events:
            key = digest(encode((account, epic)))
            stamp = timestamp(datetime.fromisoformat(at))
            low, high = bounds.get(key, (stamp, stamp))
            bounds[key] = (min(low, stamp), max(high, stamp))
            counts[key][kind] += 1
            if amount is not None:
                totals[key][status + "/" + currency] += number(amount)
            links.update(encode((key, ref, parent)).encode())
        for row in db.execute(
            "SELECT p.account_ref,p.instrument_id,t.proposal_id,t.transition_id,"
            "t.order_id,t.position_id,t.risk_decision_id FROM proposal_transitions t "
            "JOIN trade_proposals p USING(proposal_id) ORDER BY t.sequence"
        ):
            links.update(encode(row).encode())
        for row in db.execute(
            "SELECT proposal_id,correlation_id,entity_type,entity_id "
            "FROM proposal_correlations ORDER BY sequence"
        ):
            links.update(encode(row).encode())
        for body, checksum in db.execute(
            "SELECT payload_json,payload_sha256 FROM paper_session_snapshots ORDER BY sequence"
        ):
            if digest(body) != checksum:
                raise ValueError("Empreinte Paper incorrecte")
            checkpoint = _checkpoint_summary(json.loads(body))
    # Stable JSON types and exact decimal strings; raw account identifiers never exported.
    return json.loads(
        encode(
            dict(
                schema=7,
                tables=tables,
                events=counts,
                dates=bounds,
                money=totals,
                relationships=links.hexdigest(),
                latest_paper=checkpoint,
            )
        )
    )


def _copy(path: Path, target: Path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Fichier local ordinaire requis")
    target.parent.mkdir(parents=True, exist_ok=True)
    with path.open("rb") as src, target.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    checksum = _file_id(target)
    if _file_id(path) != checksum:
        raise ValueError("Fichier modifié pendant la sauvegarde")
    return checksum


def _check_config(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if is_secret_key(key) or key.lower() in {"xst", "credentials", "ig_password"}:
                raise ValueError("Paramètre sensible interdit")
            _check_config(item)
    elif isinstance(value, list):
        for item in value:
            _check_config(item)


def snapshot(database: Path, destination: Path, *, config: Path | None = None, logs=()):
    """Un répertoire neuf et un manifeste écrit en dernier, après tous les contrôles."""
    expected = audit(database)
    if config:
        _check_config(json.loads(config.read_text(encoding="utf-8-sig")))
    destination.mkdir(parents=True, exist_ok=False)
    attachments = {}
    if config:
        attachments["config.json"] = _copy(config, destination / "config.json")
    for path in logs:
        if not _LOG.fullmatch(path.name):
            raise ValueError("Extension de journal non prise en charge")
        name = "logs/" + path.name
        attachments[name] = _copy(path, destination / name)
    db = destination / _DATA
    db.parent.mkdir(exist_ok=True)
    backup(database, db)
    if audit(db) != expected:
        raise ValueError("Base modifiée pendant la copie · recommencer vers un autre dossier")
    manifest = dict(version=1, legacy=expected, attachments=attachments)
    with (destination / _REPORT).open("x", encoding="utf-8") as file:
        json.dump(manifest, file, ensure_ascii=False, indent=2, sort_keys=True)
    return manifest


def verify(bundle: Path):
    manifest = json.loads((bundle / _REPORT).read_text(encoding="utf-8"))
    if manifest.get("version") != 1 or audit(bundle / _DATA) != manifest.get("legacy"):
        raise ValueError("Sauvegarde absente, altérée ou incompatible")
    for name, expected in manifest["attachments"].items():
        if name != "config.json" and not (
            name.startswith("logs/") and _LOG.fullmatch(name.removeprefix("logs/"))
        ):
            raise ValueError("Chemin de pièce jointe interdit")
        path = bundle / name
        if path.is_symlink() or not path.resolve().is_relative_to(bundle.resolve()):
            raise ValueError("Emplacement externe interdit")
        if _file_id(path) != expected:
            raise ValueError("Préférences ou journaux altérés")
    return manifest


def migrate(bundle: Path, index: Path):
    manifest = verify(bundle)
    if index.resolve().is_relative_to(bundle.resolve()):
        raise ValueError("Conserver l'index séparé de la sauvegarde")
    ledger = Ledger(index)
    expected = manifest["legacy"]["tables"]
    if json.loads(encode(ledger.migrate(bundle / _DATA))) != expected:
        raise ValueError("Écart après indexation")
    with source(index) as db:
        (count,) = db.execute("SELECT COUNT(*) FROM cycle WHERE stage='v1-lecture'").fetchone()
    return count


def restore(bundle: Path, destination: Path):
    manifest = verify(bundle)
    if destination.resolve().is_relative_to(bundle.resolve()):
        raise ValueError("Destination distincte de la sauvegarde requise")
    destination.mkdir(parents=True, exist_ok=False)
    db = destination / _DATA
    db.parent.mkdir()
    backup(bundle / _DATA, db)
    if audit(db) != manifest["legacy"]:
        raise ValueError("Écart de restauration")
    for name, checksum in manifest["attachments"].items():
        if _copy(bundle / name, destination / name) != checksum:
            raise ValueError("Pièce jointe modifiée pendant la restauration")
    return db
