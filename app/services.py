import math
from io import BytesIO
from datetime import date, datetime, time
from typing import Any

import matplotlib
import pandas as pd
import yfinance as yf
from matplotlib import pyplot as plt

matplotlib.use("Agg")


def _to_numeric(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    for col in columns:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def get_live_price(symbol: str) -> float:
    ticker = yf.Ticker(symbol)
    intraday = ticker.history(period="1d", interval="1m")
    if not intraday.empty:
        return float(intraday["Close"].iloc[-1])

    daily = ticker.history(period="5d", interval="1d")
    if daily.empty:
        raise ValueError(f"No price data available for {symbol}.")
    return float(daily["Close"].iloc[-1])


def get_available_expirations(symbol: str) -> list[str]:
    ticker = yf.Ticker(symbol)
    return list(ticker.options)


def fetch_options_chain(symbol: str, expiration_date: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    ticker = yf.Ticker(symbol)
    expirations = list(ticker.options)
    if not expirations:
        raise ValueError(f"No option expirations available for {symbol}.")

    if expiration_date is None:
        expiration_date = expirations[0]
    elif expiration_date not in expirations:
        raise ValueError(f"Expiration date {expiration_date} not available for {symbol}.")

    chain = ticker.option_chain(expiration_date)
    calls = chain.calls.copy()
    puts = chain.puts.copy()

    calls["type"] = "call"
    puts["type"] = "put"
    calls["expiration"] = expiration_date
    puts["expiration"] = expiration_date

    return calls, puts, expiration_date


def _resolve_session_date(index_dates: list[date], reference_date: str | None) -> date | None:
    if not index_dates:
        return None

    unique_dates = sorted(set(index_dates))
    if reference_date:
        target = pd.to_datetime(reference_date, errors="coerce")
        if pd.isna(target):
            return None
        target_date = target.date()
        eligible = [d for d in unique_dates if d <= target_date]
        return eligible[-1] if eligible else None

    today = datetime.now().date()
    eligible = [d for d in unique_dates if d < today]
    return eligible[-1] if eligible else unique_dates[-1]


def calculate_rth_fib_levels(symbol: str, reference_date: str | None = None) -> tuple[dict[str, float], str | None]:
    ticker = yf.Ticker(symbol)
    hist_data = ticker.history(interval="5m", period="30d")
    if hist_data.empty:
        return {}, None

    session_date = _resolve_session_date(list(hist_data.index.date), reference_date)
    if session_date is None:
        return {}, None

    rth_data = hist_data.loc[
        (hist_data.index.date == session_date)
        & (hist_data.index.time >= time(9, 30))
        & (hist_data.index.time <= time(16, 0))
    ]

    if rth_data.empty:
        return {}, None

    session_low = float(rth_data["Low"].min())
    session_high = float(rth_data["High"].max())
    session_range = session_high - session_low

    levels = {
        "Prior Day Low": session_low,
        "0.118": session_low + session_range * 0.118,
        "0.236": session_low + session_range * 0.236,
        "0.382": session_low + session_range * 0.382,
        "0.50": session_low + session_range * 0.5,
        "0.618": session_low + session_range * 0.618,
        "0.882": session_low + session_range * 0.882,
        "Prior Day High": session_high,
        "1.118": session_high + session_range * 0.118,
        "1.272": session_high + session_range * 0.272,
        "1.414": session_high + session_range * 0.414,
        "1.618": session_high + session_range * 0.618,
        "-0.118": session_low - session_range * 0.118,
        "-0.272": session_low - session_range * 0.272,
        "-0.414": session_low - session_range * 0.414,
        "-0.618": session_low - session_range * 0.618,
    }
    return levels, session_date.isoformat()


def _build_gex_rows(calls: pd.DataFrame, puts: pd.DataFrame) -> pd.DataFrame:
    calls = calls.copy()
    puts = puts.copy()

    calls = _to_numeric(calls, ["strike", "gamma", "openInterest", "volume", "impliedVolatility"])
    puts = _to_numeric(puts, ["strike", "gamma", "openInterest", "volume", "impliedVolatility"])

    calls["gex_oi"] = calls["gamma"].fillna(0) * calls["openInterest"].fillna(0) * 100
    puts["gex_oi"] = -puts["gamma"].fillna(0) * puts["openInterest"].fillna(0) * 100

    calls["gex_volume"] = calls["gamma"].fillna(0) * calls["volume"].fillna(0) * 100
    puts["gex_volume"] = -puts["gamma"].fillna(0) * puts["volume"].fillna(0) * 100

    calls["side"] = "call"
    puts["side"] = "put"

    cols = ["contractSymbol", "strike", "side", "gex_oi", "gex_volume", "openInterest", "volume", "impliedVolatility"]
    combined = pd.concat([calls[cols], puts[cols]], ignore_index=True)
    combined.rename(
        columns={
            "contractSymbol": "contract_id",
            "openInterest": "open_interest",
            "impliedVolatility": "implied_volatility",
        },
        inplace=True,
    )
    return combined


def _safe(value: Any) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    return value


def build_live_snapshot(
    symbol: str,
    expiration_date: str | None = None,
    strike_sigma: float = 0.25,
    reference_date: str | None = None,
) -> dict[str, Any]:
    price = get_live_price(symbol)
    calls, puts, expiry = fetch_options_chain(symbol, expiration_date)
    combined = _build_gex_rows(calls, puts)

    strike_std = float(combined["strike"].std()) if not combined.empty else 0.0
    if strike_std > 0:
        lower_bound = price - strike_sigma * strike_std
        upper_bound = price + strike_sigma * strike_std
        combined = combined[(combined["strike"] >= lower_bound) & (combined["strike"] <= upper_bound)].copy()

    combined.sort_values("strike", inplace=True)

    if combined.empty:
        rows: list[dict[str, Any]] = []
        max_pos = None
        max_neg = None
    else:
        max_pos_idx = combined["gex_oi"].idxmax()
        max_neg_idx = combined["gex_oi"].idxmin()
        max_pos = combined.loc[max_pos_idx]
        max_neg = combined.loc[max_neg_idx]

        rows = []
        ranked = combined.reindex(combined["gex_oi"].abs().sort_values(ascending=False).index).head(50)
        for _, row in ranked.iterrows():
            rows.append(
                {
                    "contract_id": row["contract_id"],
                    "strike": _safe(float(row["strike"])),
                    "side": row["side"],
                    "gex_oi": _safe(float(row["gex_oi"])),
                    "gex_volume": _safe(float(row["gex_volume"])),
                    "open_interest": _safe(float(row["open_interest"])),
                    "volume": _safe(float(row["volume"])),
                    "implied_volatility": _safe(float(row["implied_volatility"])),
                }
            )

    fib_levels, fib_reference_date = calculate_rth_fib_levels(symbol, reference_date=reference_date)

    total_gex_oi = _safe(float(combined["gex_oi"].sum())) if not combined.empty else 0.0
    total_gex_vol = _safe(float(combined["gex_volume"].sum())) if not combined.empty else 0.0

    return {
        "symbol": symbol,
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "expiration": expiry,
        "reference_date": fib_reference_date,
        "price": _safe(price),
        "total_gex_oi": total_gex_oi,
        "total_gex_volume": total_gex_vol,
        "max_positive_gex": {
            "strike": _safe(float(max_pos["strike"])),
            "value": _safe(float(max_pos["gex_oi"])),
        }
        if max_pos is not None
        else None,
        "max_negative_gex": {
            "strike": _safe(float(max_neg["strike"])),
            "value": _safe(float(max_neg["gex_oi"])),
        }
        if max_neg is not None
        else None,
        "fib_levels": {k: _safe(float(v)) for k, v in fib_levels.items()},
        "rows": rows,
    }


def generate_gex_plot_png(snapshot: dict[str, Any]) -> bytes:
    rows = snapshot.get("rows", [])
    if not rows:
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.text(0.5, 0.5, "No options data available", ha="center", va="center")
        ax.axis("off")
        buffer = BytesIO()
        fig.savefig(buffer, format="png", dpi=140, bbox_inches="tight")
        plt.close(fig)
        return buffer.getvalue()

    df = pd.DataFrame(rows)
    df["strike"] = pd.to_numeric(df["strike"], errors="coerce")
    df["gex_oi"] = pd.to_numeric(df["gex_oi"], errors="coerce")
    df["gex_volume"] = pd.to_numeric(df["gex_volume"], errors="coerce")
    df = df.dropna(subset=["strike", "gex_oi", "gex_volume"]).sort_values("strike")

    fig, ax = plt.subplots(figsize=(12, 8))

    calls = df[df["side"] == "call"]
    puts = df[df["side"] == "put"]
    if not calls.empty:
        ax.barh(calls["strike"], calls["gex_oi"] / 1e6, color="#6BAA75", alpha=0.85, label="Calls GEX OI (M)")
    if not puts.empty:
        ax.barh(puts["strike"], puts["gex_oi"] / 1e6, color="#8A63D2", alpha=0.85, label="Puts GEX OI (M)")

    price = snapshot.get("price")
    if price is not None:
        ax.axhline(float(price), color="#111111", linestyle="--", linewidth=1.2, label=f"Spot {float(price):.2f}")

    for level_name, value in snapshot.get("fib_levels", {}).items():
        if value is not None:
            ax.axhline(float(value), color="#1f77b4", alpha=0.12, linewidth=0.8)
            if level_name in ("Prior Day Low", "Prior Day High", "0.50"):
                ax.text(
                    1.01,
                    float(value),
                    level_name,
                    transform=ax.get_yaxis_transform(),
                    va="center",
                    fontsize=8,
                    color="#1f77b4",
                )

    ax.set_xlabel("Gamma Exposure (Millions)")
    ax.set_ylabel("Strike")
    ax.set_title(
        f"{snapshot.get('symbol', '')} GEX | Exp: {snapshot.get('expiration', '-')}"
        f" | Ref: {snapshot.get('reference_date', '-')}"
    )
    ax.grid(axis="y", linestyle="--", alpha=0.3)
    ax.legend(loc="upper left")

    fig.tight_layout()
    buffer = BytesIO()
    fig.savefig(buffer, format="png", dpi=140)
    plt.close(fig)
    return buffer.getvalue()
