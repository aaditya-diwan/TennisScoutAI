"""TennisScout AI — Streamlit UI.

Run with:  streamlit run ui/app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow "streamlit run ui/app.py" from the repo root without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st

from tennisscout.app import ScoutSession
from tennisscout.config import VENUE_CITY_MAP, get_settings

st.set_page_config(page_title="TennisScout AI", page_icon="🎾", layout="wide")

st.title("🎾 TennisScout AI")
st.caption("Multi-source scouting reports: live rankings, form, H2H, news, weather, and tactics.")

# ── Sidebar: configuration status ────────────────────────────────────────────
settings = get_settings()
with st.sidebar:
    st.header("Setup")
    missing = settings.missing_keys()
    if missing:
        st.error(f"Missing keys in .env: {', '.join(missing)}")
    else:
        st.success("API keys configured")
    st.caption(f"Model: `{settings.openai_model}`")
    use_rag = st.toggle("Use tactical knowledge base (RAG)", value=True)
    st.divider()
    st.caption("Known venues: " + ", ".join(sorted({v.split(',')[0] for v in VENUE_CITY_MAP.values()})))

# ── Input form ────────────────────────────────────────────────────────────────
with st.form("matchup"):
    col1, col2, col3 = st.columns([2, 2, 2])
    player1 = col1.text_input("Player 1", placeholder="Carlos Alcaraz")
    player2 = col2.text_input("Player 2", placeholder="Jannik Sinner")
    venue = col3.text_input("Venue / city (optional)", placeholder="Wimbledon")
    submitted = st.form_submit_button("Generate scouting report", type="primary",
                                      use_container_width=True)

if submitted:
    if not player1.strip() or not player2.strip():
        st.warning("Enter both player names.")
        st.stop()
    if missing:
        st.error("Configure the missing API keys in .env first.")
        st.stop()

    status = st.status("Starting analysis…", expanded=True)

    def progress(msg: str) -> None:
        status.write(msg)

    try:
        session = ScoutSession(on_progress=progress, use_rag=use_rag)
    except RuntimeError as exc:
        st.error(str(exc))
        st.stop()

    with st.spinner("Gathering data and writing the report (1–3 minutes)…"):
        result = session.generate_report(player1.strip(), player2.strip(), venue.strip() or None)

    status.update(label="Analysis complete", state="complete", expanded=False)
    st.session_state["session"] = session
    st.session_state["result"] = result
    st.session_state["players"] = (player1.strip(), player2.strip())
    st.session_state["followups"] = []

# ── Results ───────────────────────────────────────────────────────────────────
result = st.session_state.get("result")
if result:
    p1, p2 = st.session_state["players"]

    for warning in result.security_warnings:
        st.warning(f"Security check: {warning}")

    if result.prediction:
        pred = result.prediction
        st.subheader("Prediction")
        baseline_pct = pred.get("baseline_win_probability_pct")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Predicted winner", pred["predicted_winner"])
        c2.metric(
            "Win probability", f"{pred['win_probability_pct']:.0f}%",
            delta=(f"{pred['win_probability_pct'] - baseline_pct:+.0f} vs Elo"
                   if baseline_pct is not None else None),
        )
        c3.metric("Elo baseline", f"{baseline_pct:.0f}%" if baseline_pct is not None else "—")
        c4.metric("Confidence", pred["confidence"])
        if pred.get("injury_concerns") and pred["injury_concerns"].lower() != "none detected":
            st.error(f"Injury concerns: {pred['injury_concerns']}")
        with st.expander("Key factors", expanded=True):
            for factor in pred["key_factors"]:
                st.markdown(f"- {factor}")

    charts_dir = settings.output_dir
    chart_files = [
        ("Recent form", charts_dir / "form_chart.png"),
        ("Head-to-head", charts_dir / "h2h_chart.png"),
        ("Surface win rates", charts_dir / "surface_chart.png"),
        ("Venue weather", charts_dir / "weather_chart.png"),
    ]
    existing = [(t, p) for t, p in chart_files if p.exists()]
    if existing:
        st.subheader("Charts")
        cols = st.columns(2)
        for i, (title, path) in enumerate(existing):
            with cols[i % 2]:
                st.image(str(path), caption=title, use_container_width=True)

    st.subheader("Full report")
    if result.report:
        st.markdown(result.report)
        st.download_button(
            "Download report (markdown)",
            data=result.report,
            file_name=f"scouting_{p1}_vs_{p2}.md".replace(" ", "_").lower(),
            mime="text/markdown",
        )
    else:
        st.error("The agent did not produce a report. See the tool trace below.")

    with st.expander("Tool call trace"):
        for record in result.trace:
            icon = "❌" if record.error else "✅"
            st.markdown(f"{icon} `{record.name}` ({record.duration_s}s)")
            if record.error:
                st.caption(f"Error: {record.error}")

    # ── Follow-up chat ────────────────────────────────────────────────────────
    st.subheader("Follow-up questions")
    for q, a in st.session_state.get("followups", []):
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            st.markdown(a)

    question = st.chat_input("Ask about this matchup…")
    if question:
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Thinking…"):
                followup = st.session_state["session"].ask_followup(question)
            answer = followup.report or "Could not generate a response."
            st.markdown(answer)
        st.session_state["followups"].append((question, answer))
else:
    st.info("Enter two players (and optionally a venue) to generate a report.")
