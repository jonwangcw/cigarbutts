"""yfinance wrapper for historical price and volume data."""

import logging

import yfinance as yf

logger = logging.getLogger(__name__)


def get_price_on_date(ticker: str, date: str) -> float | None:
    """Return the closing price for ticker on or immediately before date.

    Fetches a small window of recent history ending on date and returns
    the last available closing price. Returns None if the ticker cannot
    be resolved (e.g. delisted) or if no data is available.

    Args:
        ticker: Stock ticker symbol.
        date: ISO date string (YYYY-MM-DD).

    Returns:
        Closing price as float, or None.
    """
    try:
        t = yf.Ticker(ticker)
        hist = t.history(end=date, period="5d")
        if hist.empty:
            logger.warning("No price data for ticker=%s on or before date=%s", ticker, date)
            return None
        return float(hist["Close"].iloc[-1])
    except Exception as e:
        logger.warning("yfinance price fetch failed: ticker=%s date=%s error=%s", ticker, date, e)
        return None


def get_30day_avg_dollar_volume(ticker: str, as_of_date: str) -> float | None:
    """Return the 30-day average daily dollar volume ending on as_of_date.

    Dollar volume = close price * share volume for each trading day.
    Returns None if the ticker cannot be resolved or data is insufficient.

    Args:
        ticker: Stock ticker symbol.
        as_of_date: ISO date string (YYYY-MM-DD) — the end of the 30-day window.

    Returns:
        Average daily dollar volume as float, or None.
    """
    try:
        t = yf.Ticker(ticker)
        # Fetch ~35 calendar days to ensure we get 30 trading days
        hist = t.history(end=as_of_date, period="35d")
        if hist.empty:
            logger.warning(
                "No volume data for ticker=%s as_of_date=%s", ticker, as_of_date
            )
            return None
        # Use up to the last 30 trading days
        hist = hist.tail(30)
        dollar_volume = hist["Close"] * hist["Volume"]
        return float(dollar_volume.mean())
    except Exception as e:
        logger.warning(
            "yfinance volume fetch failed: ticker=%s as_of_date=%s error=%s",
            ticker, as_of_date, e,
        )
        return None
