# R07 — ig demo and supervised gate

> **PRD Policy:** **PROJECT (editable)** — TradingIG V1.2 reconstruction.

**Last updated:** 2026-10-23

**Status:** COMPLETE WITH EXPLICIT UNSUPPORTED CAPABILITIES. Authenticated DEMO read access,
accounts, positions, working orders, bounded activity, market metadata and representative `PRICE`
streaming are validated. One separately authorized minimum-size CFD create/confirm/stop-update/close
probe completed with final zero open positions. Barrière, Option, working-order and LIVE execution
remain `UNSUPPORTED`; general broker execution is not activated.

**Extension du 10 décembre 2026.** Les ordres natifs STOP et LIMIT du
pilote CFD France 40 ont un parcours manuel DEMO vérifié hors ligne.
La qualification authentifiée est prévue en séance. La fiche de
qualification Barrière reste en lecture seule. La sélection du KO à
l’envoi demande son propre contrat auprès d’IG.
[Vérification groupée](../../../codex/tasks/2026-12-10_demo-ko-ordres/verification.md)

**Extension du 12 décembre 2026.** La GUI V2 propose un pilote manuel
LIVE dédié au CFD France 40 EUR. Le démarrage standard conserve l’accès
LIVE en lecture seule. Le démarrage dédié permet l’achat, la vente, le
resserrement du stop, la clôture et la gestion des ordres en attente.
Les ouvertures exigent un armement par session et chaque opération
exige une confirmation individuelle identifiant le compte réel. Le
parcours et la réconciliation sont vérifiés avec un courtier fictif.
La qualification sur un compte LIVE est une recette distincte.
[Vérification de la dernière passe](../../../codex/tasks/2026-12-12_recette-finale/verification.md)

**Prerequisite:** [R06](R06_paper_and_trade_manager.md) completed with actual evidence. [Canonical source sequence and SR boundaries](../../05_coding_agent/sr41_development_workflow.md).

## Goal

Collect IG CFD/Barriers/Options capability evidence and validate demo/supervised execution gates.

## Non-goals

No task is launched by reading this specification. No automatic branch switch, dependency installation, broker action or deployment.

## Constraints

This phase document does not authorize real-account actions. Source §9 demands specific authorization for any later real capability test.

## Acceptance criteria

Sanitized demo evidence, explicit account checks, timeout reconciliation and capability matrix.

## Testing notes

Use phase-appropriate unit/contract/replay or native Windows UI checks from [the acceptance matrix](../../90_quality/acceptance_matrix.md) and [testing strategy](../../90_quality/testing.md). Record actual commands, results and limitations; do not mark acceptance based only on this document.

## Requirement references

- [Source chapter 5](../../30_feature/F001_ig_connection_and_settings.md)
- [Source chapter 8](../../30_feature/F006_ticket_builder_and_risk_engine.md)
- [Source chapter 9](../../30_feature/F007_software_pending_orders.md)
- [Source chapter 20](../../01_product/risks_and_assumptions.md)
