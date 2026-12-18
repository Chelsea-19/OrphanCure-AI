"""Optional local Streamlit UI for human spot-checking Multi-LLM Blind Evaluation disagreements.

Run locally:
    streamlit run app/ui/spot_check.py

Never exposes API keys or uploads private cached abstracts. Adjudications are written locally
to gitignored private_cache/spot_check_adjudications.jsonl.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="OrphanCure Spot-Check Adjudication", layout="wide")
st.title("OrphanCure — Model-Assisted Disagreement Spot-Check")
st.warning(
    "This interface reviews disagreements from **Model-Assisted Multi-LLM Blind Evaluation** "
    "(e.g., Gemini + Qwen). Model outputs are NOT human expert validation; only explicitly "
    "signed spot-check rows below represent human review."
)

col_cfg1, col_cfg2, col_cfg3 = st.columns(3)
with col_cfg1:
    queue_path_str = st.text_input(
        "Multi-judge report JSON",
        value="private_cache/multi_judge_report.json",
    )
with col_cfg2:
    packet_path_str = st.text_input(
        "Blinded task packet JSON",
        value="audit/blind.json",
    )
with col_cfg3:
    abstracts_path_str = st.text_input(
        "Local private abstracts snapshot JSON",
        value="private_cache/pubmed_abstracts/snapshots/blind_v1/abstracts.json",
    )

out_path = Path("private_cache/spot_check_adjudications.jsonl")

queue_path = Path(queue_path_str)
if not queue_path.exists():
    st.info(
        f"Report file `{queue_path}` not found yet. Generate it via "
        "`python -m evidence_review.multi_judge --judge-a ... --judge-b ... --out private_cache/multi_judge_report.json`."
    )
    st.stop()

report = json.loads(queue_path.read_text(encoding="utf-8-sig"))
packet = (
    json.loads(Path(packet_path_str).read_text(encoding="utf-8-sig"))
    if Path(packet_path_str).exists()
    else {}
)
abstracts = (
    json.loads(Path(abstracts_path_str).read_text(encoding="utf-8-sig"))
    if Path(abstracts_path_str).exists()
    else {}
)

m1, m2, m3, m4 = st.columns(4)
m1.metric("Label Cohen's Kappa", str(report.get("label_cohens_kappa", {}).get("kappa")))
m2.metric("Joint Evidence Coverage", str(report.get("joint_evidence_coverage")))
m3.metric("Judge A Abstention", str(report.get("judge_a", {}).get("abstention_rate_within_recorded")))
m4.metric("Disagreements", str(len(report.get("disagreement_queue", []))))

queue = report.get("disagreement_queue", [])
if not queue:
    st.success("No disagreements in this report.")
    st.stop()

reviewer_id = st.text_input("Human spot-checker ID (local record only)", value="human/spot_checker_1")
selected_idx = st.selectbox(
    "Select disagreement task",
    range(len(queue)),
    format_func=lambda i: f"{queue[i]['task_id']} (A={queue[i]['judge_a']['label']}/{queue[i]['judge_a']['scope']} vs B={queue[i]['judge_b']['label']}/{queue[i]['judge_b']['scope']})",
)
item = queue[selected_idx]
tid = item["task_id"]
task = packet.get(tid, {})
pmid = task.get("pmid", "")
abstract = abstracts.get(pmid, "")

st.subheader(f"Task `{tid}` — PMID `{pmid or 'unknown'}`")
st.markdown(f"**Claim statement:** {task.get('statement', '(load blinded packet to view)')}")
with st.expander("Frozen PubMed abstract (local private cache)", expanded=True):
    st.write(abstract or "(Abstract not loaded)")

ja_col, jb_col = st.columns(2)
with ja_col:
    st.markdown(f"**Judge A ({item['judge_a']['id']})**")
    st.json(item["judge_a"])
with jb_col:
    st.markdown(f"**Judge B ({item['judge_b']['id']})**")
    st.json(item["judge_b"])

with st.form("spot_check_form"):
    h_label = st.selectbox("Human spot-check label", ["SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "INDETERMINATE"])
    h_scope = st.selectbox("Human spot-check scope", ["DIRECT", "BACKGROUND", "NARROWER", "UNCLEAR"])
    h_note = st.text_area("Short adjudication rationale (non-sensitive)")
    submitted = st.form_submit_button("Save local spot-check record")
    if submitted:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "spot_checker": reviewer_id.strip() or "human/spot_checker_1",
            "task_id": tid,
            "fingerprint": item["fingerprint"],
            "human_label": h_label,
            "human_scope": h_scope,
            "note": h_note.strip(),
            "model_assisted_judge_a": item["judge_a"],
            "model_assisted_judge_b": item["judge_b"],
        }
        with out_path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(record, ensure_ascii=False) + "\n")
        st.success(f"Saved local spot-check decision to `{out_path}`.")
