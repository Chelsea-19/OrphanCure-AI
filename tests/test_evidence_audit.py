import json
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd
import pytest

from app.config.settings import Settings

from app.evaluation.claim_metrics import measure_claims
from app.evaluation.full_pipeline_eval import _label_from_report, normalize_full_pipeline_output, summarize_full_pipeline_results
from app.evaluation.replay import DATA, ROOT, load, packet, read_arm, summarize
from app.models.claims import Claim
from app.models.state import UnifiedRunState
from app.orchestrator.quality_gate import QualityGate
from app.verification.evidence_verifier import EvidenceVerifier


def test_support_and_trace_are_independent():
    scores = measure_claims([
        {"verification_status": "VERIFIED", "support_label": "CONTRADICTED"},
        {"verification_status": "UNVERIFIED"},
        {"verification_status": "PARTIALLY_VERIFIED", "support_label": "SUPPORTED"},
        {"support_label": "UNSUPPORTED"}, {"support_label": "INDETERMINATE"}, {},
    ])
    assert scores["n_unknown_claims"] == 3
    assert scores["n_contradicted_claims"] == scores["n_unsupported_claims"] == 1
    assert scores["n_unreviewed_claims"] == 2
    assert scores["unsupported_claim_rate"] == pytest.approx(1 / 3)
    assert scores["citation_verified_rate"] == pytest.approx(1 / 6)
    with pytest.raises(ValueError):
        measure_claims([{"support_label": "MAYBE"}])


def test_zero_skipped_and_partial():
    assert measure_claims([])["citation_coverage"] is None
    skipped = normalize_full_pipeline_output({}, "no_verifier", {"claims": [{"verification_status": "UNVERIFIED"}]})
    assert skipped["n_skipped_claims"] == 1 and skipped["n_unverified_claims"] == 0
    assert skipped["citation_verified_rate"] is skipped["unsupported_claim_rate"] is None
    frame = pd.DataFrame([skipped, dict(skipped, expected_label="positive", predicted_label="positive",
                                        status="partial_success")])
    stats = summarize_full_pipeline_results(frame, "no_verifier")
    assert stats["n_evaluated_pairs"] == 0 and stats["n_abstentions"] == 1
    assert stats["claim_counts"]["n_claims"] == 1


@pytest.mark.parametrize("claims", [[], [Claim(statement="Claim with no source")]])
def test_missing_evidence_abstains(claims):
    state = UnifiedRunState(draft_claims=claims, final_report={"conclusion": "Valid"})
    verifier = EvidenceVerifier(state)
    verifier.verify_all()
    verifier.verify_all()
    assert _label_from_report(state.final_report) == ""
    assert state.final_report["verification_summary"]["status"] != "Passed"
    assert len(state.final_report["risk_flags"]) == 1
    assert all(not c.risk_flags for c in state.draft_claims)


def test_control_keeps_gate_and_budget():
    gate = QualityGate(UnifiedRunState(), None, SimpleNamespace(quality_threshold=0.7, max_reruns=1))
    with patch.object(EvidenceVerifier, "verify_all") as check, patch.object(gate, "_execute_targeted_rerun") as retry:
        assert gate.evaluate_and_act(verify_citations=False) == "rerun"
        assert gate.evaluate_and_act(verify_citations=False) == "max_reruns_reached"
        check.assert_not_called()
        retry.assert_called_once()


def test_refresh_sources_then_synthesize_once():
    gate = QualityGate(UnifiedRunState(), None, Settings())
    order = []
    with patch("app.orchestrator.quality_gate.LiteratureAgent.execute", side_effect=lambda: order.append("read")), \
         patch("app.orchestrator.quality_gate.SynthesisCriticAgent.execute", side_effect=lambda: order.append("write")):
        gate._execute_targeted_rerun(gate._rerun_plan(["SynthesisCriticAgent", "LiteratureAgent"]))
    assert order == ["read", "write"]


def test_snapshot_contract():
    pairs, manifest = load()
    assert len(manifest) == 102
    s = summarize(pairs)
    assert s["joint"] == 41 and s["bothClaims"] == 25 and s["wins"] == [2, 1]
    assert s["full"]["trace"] == {"VERIFIED": 48, "PARTIALLY_VERIFIED": 7, "UNVERIFIED": 7}
    assert s["no_verifier"]["trace"] == {"SKIPPED": 66}
    for arm in ["full", "no_verifier"]:
        assert s[arm]["empty"] + s[arm]["partial"] + s[arm]["withClaims"] == 50
    blind = packet(list(reversed(pairs)))
    assert len(blind) == 6 and all(set(task) == {"statement", "pmid"} for task in blind.values())
    assert blind == json.loads((ROOT / "audit/blind.json").read_text())


def test_invalid_id_fails_before_report_access(tmp_path):
    csv = (DATA / "per_pair_results_full.csv").read_text().splitlines()
    (tmp_path / "per_pair_results_full.csv").write_text(csv[0] + "\n../outside," + csv[1].split(",", 1)[1])
    with pytest.raises(ValueError, match="Invalid"):
        read_arm(tmp_path, "full", {})


def test_failed_resynthesis_does_not_reuse_stale_claims():
    from app.agents.synthesis_critic import SynthesisCriticAgent
    from app.models.entities import Entity

    state = UnifiedRunState(draft_claims=[Claim()], verified_claims=[Claim()],
                            drug_entity=Entity(id="1", name="D", entity_type="drug", source_method="auto"),
                            disease_entity=Entity(id="2", name="X", entity_type="disease", source_method="auto"))
    agent = SynthesisCriticAgent(state, None, Settings())
    with patch.object(agent, "_call_synthesis_llm", return_value={"error": "offline"}):
        agent.execute()
    assert state.final_report == {"error": "offline"}
    assert not state.draft_claims and not state.verified_claims
