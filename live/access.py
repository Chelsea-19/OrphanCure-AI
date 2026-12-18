import hashlib
import hmac
import os
import streamlit as st

def invited() -> bool:
    expected = os.getenv("INVITE_SHA256", "")
    if len(expected) != 64:
        st.warning("Live access is unavailable. Please use the recorded runs.")
        return False
    if st.session_state.get("_accepted_digest") == expected:
        return True
    st.subheader("Evidence agent · Invitation required")
    st.caption("Enter your invitation code to review a citation. No name or email required.")
    with st.form("access", clear_on_submit=True):
        code = st.text_input("Invitation code", type="password", max_chars=64)
        submit = st.form_submit_button("Unlock agent")
    if submit:
        if hmac.compare_digest(hashlib.sha256(code.strip().encode()).hexdigest(), expected):
            st.session_state["_accepted_digest"] = expected
            st.rerun()
        st.error("Invalid invitation code.")
    return False
