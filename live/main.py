"""Invitation-only live citation audit. No private corpus or arbitrary input."""
import json
import os
from html.parser import HTMLParser
from pathlib import Path
from time import monotonic

import requests
import streamlit as st
from google import genai
from google.genai import types

from access import invited
from demo_quota import reserve
from evidence_review.hardened_judge import (
    HARDENED_JUDGE_PROMPT_V2, RETRYABLE_FORMAT_QUOTE_CATEGORIES,
    HardenedJudgment, build_repair_prompt, evaluate_v2_attempt,
)

CASES = json.loads(Path(__file__).with_name("cases.json").read_text())
MODEL = os.environ["GEMINI_MODEL"]


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, text):
        self.parts.append(text.strip())


def retrieve(pmid):
    response = requests.get(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={"query": f"SRC:MED AND EXT_ID:{pmid}", "format": "json", "resultType": "core"},
        timeout=12,
    )
    response.raise_for_status()
    article, = response.json()["resultList"]["result"]
    if article["id"] != pmid or article["source"] != "MED" or article.get("license") not in ("cc by", "cc0"):
        raise ValueError("Record unavailable")
    parser = PlainText()
    parser.feed(article["abstractText"])
    text = " ".join(filter(None, parser.parts))
    if not text or len(text) > 18000:
        raise ValueError("Source length")
    return article, text


def judge(task, repair):
    prompt = HARDENED_JUDGE_PROMPT_V2 + (" " + build_repair_prompt(repair) if repair else "")
    payload = json.dumps(task, ensure_ascii=False)
    reserve([{"content": prompt}, {"content": payload}])
    with genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(
        timeout=30000, retry_options=types.HttpRetryOptions(attempts=1)
    )) as client:
        reply = client.models.generate_content(
            model=MODEL, contents=payload,
            config=types.GenerateContentConfig(
                system_instruction=prompt, temperature=0, max_output_tokens=1600,
                response_mime_type="application/json",
                response_json_schema=HardenedJudgment.model_json_schema(),
            ),
        )
    return evaluate_v2_attempt(task, raw_text=reply.text)


st.set_page_config(page_title="OrphanCure · Live evidence review", page_icon="🔎")
st.caption("ORPHANCURE   /   LIVE CITATION REVIEW")
st.title("Does the source support the claim?")
st.markdown("[Explore recorded runs ↗](https://orphancure-ai.web.app/)  ·  [Review protocol ↗](https://github.com/Chelsea-19/OrphanCure-AI/blob/main/docs/judge_reliability_audit.md)")
st.caption("Research demonstration only. Model judgments can be wrong. No clinical validation or treatment advice.")
if not invited():
    st.stop()
st.write("Choose a claim from the frozen audit. The agent retrieves a fresh open abstract and sends it with the claim to Gemini. The original predictions stay hidden.")
key = st.selectbox("Claim", list(CASES), format_func=lambda k: CASES[k]["drug"] + " · " + CASES[k]["disease"] + " / " + k)
case = CASES[key]
st.info(case["statement"])
pmid = st.radio("Source to check", case["pmids"], format_func=lambda x: "PMID " + x, horizontal=True)
st.caption(f"{MODEL} · 5 calls/minute · 80 calls/day UTC shared · up to 2 calls per review")
if st.button("Run live review", type="primary"):
    start = monotonic()
    with st.status("Retrieving the selected record from Europe PMC…", expanded=True) as log:
        try:
            article, text = retrieve(pmid)
        except Exception:
            log.update(label="Source unavailable or license check failed. No model call made.", state="error")
            st.stop()
        st.write("01 · PMID and open license checked")
        st.text(article["title"])
        st.caption(f"{article.get('authorString', '')} · {article.get('pubYear', '')} · {article['license'].upper()} · Abstract formatting normalized")
        st.link_button("View original record ↗", "https://europepmc.org/article/MED/" + pmid)
        task = dict(statement=case["statement"], pmid=pmid, abstract=text)
        repair = None
        for attempt in range(2):
            st.write("02 · Requesting a blinded judgment" if not attempt else "03 · Retrying format or quotation once")
            try:
                row = judge(task, repair)
            except Exception:
                log.update(label="Model or shared quota unavailable. Try again later.", state="error")
                st.stop()
            repair = row["failure_category"]
            st.write("Validation · " + (repair or row["quote_status"] or row["status"]))
            if repair not in RETRYABLE_FORMAT_QUOTE_CATEGORIES:
                break
        log.update(label=f"Review finished in {monotonic()-start:.1f}s · {attempt+1} model call(s)", state="complete")
    if not row["valid"]:
        st.warning("No verified decision · " + str(repair))
    else:
        st.subheader(row["label"].title() + " · " + row["scope"].title())
        if row["span"]:
            a, b = row["span"]
            st.caption(f"Exact excerpt · characters {a}–{b} in normalized text")
            st.text(text[a:b])
        else:
            st.caption("No verbatim excerpt supplied.")
        st.caption("An exact match verifies the wording only. Inspect the source before relying on the label.")
    with st.expander("Validation trace"):
        st.json(row)
    st.link_button("Compare with the frozen agent run", "https://orphancure-ai.web.app/#" + case["pair"] + "/full")
