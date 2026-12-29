"""Streamlit chat UI over the RAG chain from rag_chain.py.

Run with: streamlit run src/app.py
"""

import streamlit as st
import time

from rag_chain import MAX_QUESTION_CHARS, build_chain

st.set_page_config(page_title="RiftPal", page_icon="\U0001f0cf")


@st.cache_resource(show_spinner="Loading rules index...")
def get_run():
    return build_chain()


st.title("RiftPal \U0001f0cf")
st.caption(
    "Ask a rules question about Riftbound TCG. Answers are grounded in the "
    'official Core Rules and Tournament Rules -- expand "Sources" on any '
    "answer to see exactly which rule excerpts were used."
)

if "messages" not in st.session_state:
    st.session_state.messages = []

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message.get("sources"):
            with st.expander("Sources"):
                for doc in message["sources"]:
                    meta = doc.metadata
                    label = meta.get("rule_number") or meta.get("section_title") or meta["source"]
                    st.markdown(f"**[{meta['source']}] {label}**")
                    st.text(doc.page_content[:500])

question = st.chat_input("Ask a rules question...", max_chars=MAX_QUESTION_CHARS)

if question:
    now = time.monotonic()
    recent = [at for at in st.session_state.get("query_times", []) if now - at < 60]
    if len(recent) >= 3:
        st.warning("Please wait a minute before asking another question.")
        st.stop()
    st.session_state.query_times = recent + [now]
    prior_messages = st.session_state.messages[-6:]
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    with st.chat_message("assistant"):
        run = get_run()
        with st.spinner("Consulting the rules..."):
            try:
                result = run(question, history=prior_messages)
            except Exception as exc:
                error_text = (
                    "Sorry, I couldn't reach the rules engine (it may be "
                    f"rate-limited). Details: {exc}"
                )
                st.error(error_text)
                st.session_state.messages.append({"role": "assistant", "content": error_text})
            else:
                st.markdown(result["answer"])
                with st.expander("Sources"):
                    for doc in result["sources"]:
                        meta = doc.metadata
                        label = (
                            meta.get("rule_number") or meta.get("section_title") or meta["source"]
                        )
                        st.markdown(f"**[{meta['source']}] {label}**")
                        st.text(doc.page_content[:500])
                st.session_state.messages.append(
                    {"role": "assistant", "content": result["answer"], "sources": result["sources"]}
                )
