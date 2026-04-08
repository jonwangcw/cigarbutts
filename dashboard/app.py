"""Streamlit dashboard for the net-net stock screener."""

import os
import sys
from datetime import date
from pathlib import Path

# Ensure project root is on sys.path when launched via `streamlit run`
sys.path.insert(0, str(Path(__file__).parent.parent))

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

# Import after load_dotenv so env vars are available for DB connections
from screener.screen import run_screen  # noqa: E402

st.set_page_config(page_title="Net-Net Stock Screener", layout="wide")
st.title("Net-Net Stock Screener")

# --- Header: date input and run button ---
col1, col2 = st.columns([2, 1])
with col1:
    screen_date = st.date_input(
        "Screen date",
        value=date.today(),
        max_value=date.today(),
        help="Results will use the most recent filing available as of this date.",
    )
with col2:
    st.write("")  # vertical alignment spacer
    run_button = st.button("Run Screen", type="primary")

# --- Sidebar filters ---
st.sidebar.header("Filters")

min_price = st.sidebar.number_input(
    "Minimum price ($)",
    min_value=0.0,
    value=1.0,
    step=0.25,
    format="%.2f",
)

min_volume = st.sidebar.number_input(
    "Min 30-day avg daily dollar volume ($)",
    min_value=0.0,
    value=0.0,
    step=10_000.0,
    format="%.0f",
    help="Set to 0 to disable this filter.",
)

exchange_options = ["NYSE", "NASDAQ", "AMEX"]
selected_exchanges = st.sidebar.multiselect(
    "Exchange",
    options=exchange_options,
    default=exchange_options,
)

st.sidebar.subheader("Market cap range ($)")
col_min, col_max = st.sidebar.columns(2)
with col_min:
    min_market_cap = st.number_input(
        "Min",
        min_value=0.0,
        value=0.0,
        step=1_000_000.0,
        format="%.0f",
        label_visibility="collapsed",
    )
with col_max:
    max_market_cap = st.number_input(
        "Max",
        min_value=0.0,
        value=0.0,
        step=1_000_000.0,
        format="%.0f",
        help="Set to 0 for no upper limit.",
        label_visibility="collapsed",
    )

# --- Results ---
if run_button:
    with st.spinner(f"Running screen for {screen_date}…"):
        try:
            results = run_screen(screen_date)
        except Exception as e:
            st.error(f"Screen failed: {e}")
            st.stop()

    total_screened = len(results)

    # Apply sidebar filters in memory
    filtered = results

    if min_price > 0:
        filtered = [r for r in filtered if r["price"] >= min_price]

    if min_volume > 0:
        filtered = [
            r for r in filtered
            if r["avg_dollar_volume"] is not None and r["avg_dollar_volume"] >= min_volume
        ]

    if selected_exchanges:
        filtered = [r for r in filtered if r["exchange"] in selected_exchanges]

    if min_market_cap > 0:
        filtered = [
            r for r in filtered
            if r["market_cap"] is not None and r["market_cap"] >= min_market_cap
        ]

    if max_market_cap > 0:
        filtered = [
            r for r in filtered
            if r["market_cap"] is not None and r["market_cap"] <= max_market_cap
        ]

    st.markdown(f"**{len(filtered)} companies qualify** (from {total_screened} screened)")

    if not filtered:
        st.info(
            f"No companies met the net-net threshold (NCAV/Price ≥ 1.5) "
            f"across {total_screened} companies screened as of {screen_date}."
        )
    else:
        df = pd.DataFrame(filtered)

        # Build display dataframe
        display = pd.DataFrame({
            "Company": df["company_name"] + " (" + df["ticker"] + ")",
            "Price": df["price"].map("${:.2f}".format),
            "NCAV/Share": df["ncav_per_share"].map("${:.2f}".format),
            "NCAV/Price Ratio": df["ncav_price_ratio"].map("{:.2f}".format),
            "Market Cap": df["market_cap"].apply(
                lambda v: f"${v:,.0f}" if v is not None else "N/A"
            ),
            "Exchange": df["exchange"],
            "Filing Date": df["filing_date"].astype(str),
            "Days Since Filing": df["days_since_filing"],
            "Source": df["source_url"].apply(
                lambda url: f'<a href="{url}" target="_blank">SEC Filing</a>' if url else ""
            ),
        })

        # Highlight rows where days_since_filing > 90 in amber
        def _highlight_stale(row: pd.Series) -> list[str]:
            days = df.loc[row.name, "days_since_filing"]
            if days > 90:
                return ["background-color: #FFF3CD"] * len(row)
            return [""] * len(row)

        styled = display.style.apply(_highlight_stale, axis=1)

        st.write(
            styled.to_html(escape=False, index=False),
            unsafe_allow_html=True,
        )

        st.caption(
            "Rows highlighted in amber have balance sheet data more than 90 days old."
        )
