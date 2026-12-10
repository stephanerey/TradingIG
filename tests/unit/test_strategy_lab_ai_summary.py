import json
from dataclasses import replace
from threading import Event, get_ident
from time import monotonic

import pytest
from PyQt5 import QtCore, QtTest, QtWidgets

from trading_ig_assistant.adapters.openai_market_context import (
    OPENAI_RESPONSES_URL,
    OpenAIHttpResponse,
)
from trading_ig_assistant.services.strategy_lab_ai_summary import (
    MAX_OUTPUT_TOKENS,
    MAX_REQUEST_BYTES,
    build_strategy_lab_ai_preview,
    run_strategy_lab_ai_summary,
)
from trading_ig_assistant.services.strategy_lab_runner import (
    StrategyLabRunner,
    StrategyLabRunRequest,
)
from trading_ig_assistant.ui.i18n.language_manager import LanguageManager
from trading_ig_assistant.ui.pages.strategy_lab_ai_dialog import StrategyLabAIDialog


@pytest.fixture(scope="module")
def experiment():
    return StrategyLabRunner().run(StrategyLabRunRequest("breakout")).experiments[0]


def _reply(output):
    return OpenAIHttpResponse(
        body=json.dumps({
            "status": "completed",
            "output": [{
                "type": "message",
                "content": [{"type": "output_text", "text": json.dumps(output)}],
            }],
        }).encode("utf-8"),
        final_url=OPENAI_RESPONSES_URL,
        content_type="application/json",
    )


def _answer():
    return {
        "summary": "Comparaison exploratoire.",
        "hypotheses": ["Comparer le résultat sur une autre période."],
        "limitations": ["Couverture d’actualité partielle."],
    }


def test_preview_is_exact_allowlisted_and_has_explicit_unknown_context(experiment):
    fold = experiment.folds[0]
    source = fold.postmortem
    observed = build_strategy_lab_ai_preview(
        experiment, fold.number, synthetic=True, model="gpt-6-luna", locale="fr_FR",
    )
    contemporary = json.loads(json.loads(observed.body)["input"])["coverage"]
    assert contemporary["calendar_evidence"] == "observed"
    assert contemporary["news_evidence"] == "observed"
    assert contemporary["timed_publications"] == source.coverage.timed_publications
    coverage = replace(source.coverage, calendar_covered_decisions=0, news_directional_decisions=0)
    variant = source.variants[0]
    report = replace(
        source,
        dataset_sha256="internal-test-dataset",
        data_source="private-account-and-source",
        coverage=coverage,
        variants=(
            replace(variant, reason_counts=(*variant.reason_counts, ("private-reason", 1))),
            *source.variants[1:],
        ),
    )
    experiment = replace(
        experiment, experiment_id="private-experiment-id",
        folds=(replace(fold, postmortem=report),),
    )
    preview = build_strategy_lab_ai_preview(
        experiment, fold.number, synthetic=False, model="gpt-6-luna", locale="fr_FR",
    )
    assert 0 < preview.request_bytes <= MAX_REQUEST_BYTES
    assert preview.estimated_cost_usd is not None
    body = json.loads(preview.body)
    assert body["store"] is False
    assert body["max_output_tokens"] == MAX_OUTPUT_TOKENS
    assert "tools" not in body
    assert "UNKNOWN/WAIT" in body["instructions"]
    facts = json.loads(body["input"])
    assert facts["source"] == "local_archive_replay"
    assert facts["coverage"]["calendar_evidence"] == "unknown"
    assert facts["coverage"]["news_evidence"] == "unknown"
    assert len(facts["variants"]) == 3
    assert set(facts) == {
        "source", "mode", "strategy", "profile", "sample_partition", "sample_decision_count",
        "currency", "coverage", "variants",
    }
    assert not any(token in preview.body for token in (
        "private-account-and-source", "private-reason", "internal-test-dataset",
        "private-experiment-id", "position_id", "entry_price", "source_url",
    ))
    captured = []

    def transport(url, headers, payload, _timeout, limit):
        assert url == OPENAI_RESPONSES_URL
        assert headers["Authorization"] == "Bearer fixture-key"
        assert limit > 0
        captured.append(payload)
        return _reply(_answer())

    result = run_strategy_lab_ai_summary(preview, api_key="fixture-key", transport=transport)
    assert captured == [preview.body.encode("utf-8")]
    assert result.hypotheses == tuple(_answer()["hypotheses"])


def test_replay_summary_rejects_nonconforming_output(experiment):
    preview = build_strategy_lab_ai_preview(
        experiment, experiment.folds[0].number, synthetic=True, model="gpt-6-luna", locale="en_US",
    )
    invalid = {**_answer(), "hypotheses": ["test"] * 4}
    with pytest.raises(ValueError, match="Invalid replay summary"):
        run_strategy_lab_ai_summary(
            preview, api_key="fixture-key", transport=lambda *_args: _reply(invalid),
        )


def test_replay_summary_dialog_defaults_to_no_and_sends_only_one_approved_request(experiment):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    language = LanguageManager("fr_FR")
    release = Event()
    entered = Event()
    requests = []
    key_threads = []
    gui_thread = get_ident()
    fold_number = experiment.folds[0].number

    def key_reader():
        key_threads.append(get_ident())
        return "fixture-key"

    def transport(_url, _headers, payload, _timeout, _limit):
        requests.append((get_ident(), payload))
        entered.set()
        if not release.wait(5):
            raise TimeoutError("test did not release its fixture")
        return _reply(_answer())

    def new_dialog():
        dialog = StrategyLabAIDialog(
            language, experiment, fold_number, synthetic=True, key_reader=key_reader,
            model="gpt-6-luna", transport=transport,
        )
        dialog.setAttribute(QtCore.Qt.WA_DontShowOnScreen)
        dialog.show()
        app.processEvents()
        return dialog

    refused = new_dialog()
    approved = None
    try:
        assert refused.no_button.isDefault()
        assert not refused.yes_button.isDefault()
        assert refused.payload.isReadOnly()
        assert "600" in refused.budget.text()
        QtTest.QTest.keyClick(refused, QtCore.Qt.Key_Return)
        app.processEvents()
        assert not refused.isVisible()
        assert not requests and not key_threads

        approved = new_dialog()
        expected = approved.payload.toPlainText().encode("utf-8")
        approved.yes_button.click()
        approved.yes_button.click()
        ui_pulses = []
        QtCore.QTimer.singleShot(0, lambda: ui_pulses.append(True))
        deadline = monotonic() + 2
        while (not entered.is_set() or not ui_pulses) and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        assert entered.is_set() and ui_pulses == [True]
        assert len(requests) == 1 and requests[0][1] == expected
        assert len(key_threads) == 1 and key_threads[0] == requests[0][0] != gui_thread
        release.set()
        while approved.result.isHidden() and monotonic() < deadline:
            QtTest.QTest.qWait(20)
        assert "Hypothèses à vérifier" in approved.result.toPlainText()
        assert "Limites de la comparaison" in approved.result.toPlainText()
    finally:
        release.set()
        refused.close()
        if approved is not None:
            approved.close()
        language.close()
        app.processEvents()
