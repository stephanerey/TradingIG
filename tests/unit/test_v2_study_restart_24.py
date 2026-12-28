"""Reprise de l'étude V2 à partir d'un journal de santé 2.0 synthétique."""

from contextlib import closing
from dataclasses import asdict, replace
from decimal import Decimal

import pytest

from scripts.replay_v2_health import BASE, TERMS, session
from trading_ig_assistant.v2 import benchmark
from trading_ig_assistant.v2.benchmark import GPT, TECH, Experiment, virtual
from trading_ig_assistant.v2.health import HealthJournal, Scope
from trading_ig_assistant.v2.risk import Terms

SOURCE = Scope("DEMO", "compte synthétique", "OBSERVE")
OLD = "Calcul indisponible · Donnée inconnue · size_step"
INCOMPLETE = replace(TERMS, size_step=None, min_stop=None, commission_close=None)


def _legacy_study(journal, monkeypatch):
    """Reproduire les deux différences de cf5117e à la création du jeu de données uniquement."""
    checked = Terms.checked

    def first_unknown(terms, *args):
        if terms.size_step is None:
            raise ValueError("Donnée inconnue · size_step")
        return checked(terms, *args)

    def old_fields(value):
        data = asdict(value)
        if isinstance(value, Terms):
            for name in ("fixed_minimum", "hypothetical", "fixed_profile"):
                del data[name]
        return data

    with monkeypatch.context() as legacy:
        legacy.setattr(Terms, "checked", first_unknown)
        legacy.setattr(benchmark, "asdict", old_fields)
        exp = Experiment(journal, SOURCE, 3200)
        session(exp, 0, "allow", 30, terms=INCOMPLETE)
        session(exp, 1, "allow", 30)


def _missing(journal, arm):
    return [
        row.data
        for row in journal.events(virtual(SOURCE, arm), kinds=("decision",), raw=True)
        if row.data["stage"] == "missing"
    ]


def _restore(journal):
    before = {scope: journal.events(scope, raw=True) for scope in journal.scopes()}
    statements = []
    journal._db.set_trace_callback(statements.append)
    try:
        exp = Experiment(journal, SOURCE, 3200)
    finally:
        journal._db.set_trace_callback(None)
    # Un INSERT ignoré pour cause de doublon ne serait pas détecté en comparant les lignes.
    assert not any(
        sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE"))
        for sql in statements
    )
    assert {scope: journal.events(scope, raw=True) for scope in journal.scopes()} == before
    return exp


def test_study_restart_preserves_legacy_rejections_and_continues(tmp_path, monkeypatch):
    path = tmp_path / "synthetic.sqlite"
    with closing(HealthJournal(path)) as journal:
        _legacy_study(journal, monkeypatch)
        for arm in (GPT, TECH):
            (rejection,) = _missing(journal, arm)
            assert rejection["reasons"] == rejection["ticket"]["reasons"] == [OLD]
            assert journal.events(virtual(SOURCE, arm), kinds=("mark",), raw=True)

    with closing(HealthJournal(path)) as journal:
        exp = _restore(journal)
        assert exp.tech.equity == exp.gpt.equity == 3230
        session(exp, 2, "allow", 30, terms=INCOMPLETE)
        for arm in (GPT, TECH):
            old, new = _missing(journal, arm)
            assert old["reasons"] == [OLD]
            expected = [OLD + " · min_stop · commission_close"]
            assert new["reasons"] == new["ticket"]["reasons"] == expected

    with closing(HealthJournal(path)) as journal:
        exp = _restore(journal)
        session(exp, 3, "allow", 30)
        assert exp.tech.equity == exp.gpt.equity == 3260
        for arm in (GPT, TECH):
            scope = virtual(SOURCE, arm)
            assert len(_missing(journal, arm)) == 2
            assert len(journal.events(scope, kinds=("mark",), raw=True)) == 2
            assert len(journal.events(scope, kinds=("fill",), raw=True)) == 4


def test_live_journal_still_rejects_conflicting_mark(tmp_path):
    with closing(HealthJournal(tmp_path / "synthetic.sqlite")) as journal:
        scope = virtual(SOURCE, TECH)
        data = dict(epic="X", bid=Decimal("1000"), ask=Decimal("1001"), fx=Decimal("1"))
        assert journal.record(scope, "mark", "m1", BASE, **data)
        assert not journal.record(scope, "mark", "m1", BASE, **data)
        with pytest.raises(ValueError, match="Doublon contradictoire"):
            journal.record(scope, "mark", "m1", BASE, **(data | {"bid": Decimal("999")}))
        (mark,) = journal.events(scope, kinds=("mark",), raw=True)
        assert mark.data["bid"] == "1000"
