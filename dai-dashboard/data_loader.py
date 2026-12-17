"""Shared data loading for all dashboard pages.

Both the sales dashboard (app.py) and the pages under pages/ import from here,
so the cached data is loaded once and reused across pages.
"""

import sys
from pathlib import Path

import polars as pl
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
from combine_transactions import DEFAULT_FOLDERS, combine_parquet, find_parquet_files  # noqa: E402

DATA_DIR = APP_DIR / "data"

# Columns holding personal data. The exploration page hides them by default.
PII_COLUMNS = {
    "customer_first_name", "customer_last_name", "customer_email", "customer_phone",
    "card_last4", "shipping_postcode",
    "first_name", "last_name", "email", "phone", "street_address", "postcode", "date_of_birth",
}


def file_signature() -> tuple:
    """File names + modification times, so the cache refreshes when data changes."""
    files = find_parquet_files([f for f in DEFAULT_FOLDERS if f.is_dir()])
    files += [DATA_DIR / "customers.parquet", DATA_DIR / "inventory.parquet"]
    return tuple((str(f), f.stat().st_mtime) for f in files if f.exists())


@st.cache_data(show_spinner="Loading transactions…")
def load_transactions(_signature: tuple) -> pl.DataFrame:
    """All daily transaction files combined into one frame with a consistent schema."""
    return combine_parquet(find_parquet_files([f for f in DEFAULT_FOLDERS if f.is_dir()]))


@st.cache_data(show_spinner="Loading customers…")
def load_customers(_signature: tuple) -> pl.DataFrame:
    return pl.read_parquet(DATA_DIR / "customers.parquet")


@st.cache_data(show_spinner="Loading inventory…")
def load_inventory(_signature: tuple) -> pl.DataFrame:
    return pl.read_parquet(DATA_DIR / "inventory.parquet")


@st.cache_data(show_spinner="Loading data…")
def load_data(_signature: tuple) -> pl.DataFrame:
    """Transaction lines enriched with revenue/cost columns, customer and inventory attributes."""
    tx = load_transactions(_signature)

    customers = load_customers(_signature).select(
        "customer_id",
        "age",
        "city",
        pl.col("country").alias("customer_country"),
        "preferred_language",
        pl.col("loyalty_tier").fill_null("Non-member"),
        "lifetime_spend_eur",
        "total_orders",
    )
    inventory = load_inventory(_signature).select(
        "sku",
        "subcategory",
        "manufacturer",
        "featured_character",
        "stock_quantity",
        "reorder_level",
        pl.col("status").alias("product_status"),
        "is_limited_edition",
        "is_exclusive",
        "avg_rating",
    )

    return (
        tx.with_columns(
            pl.col("timestamp").str.to_datetime("%Y-%m-%d %H:%M:%S").alias("ts"),
            (pl.col("line_total_eur") - pl.col("line_vat_eur")).alias("net_revenue"),
            (pl.col("quantity") * pl.col("unit_cost_eur")).alias("cost"),
        )
        .with_columns(
            pl.col("ts").dt.date().alias("date"),
            (pl.col("net_revenue") - pl.col("cost")).alias("margin"),
        )
        .join(customers, on="customer_id", how="left")
        .join(inventory, on="sku", how="left")
        .with_columns(
            pl.when(pl.col("age") < 25).then(pl.lit("<25"))
            .when(pl.col("age") < 35).then(pl.lit("25–34"))
            .when(pl.col("age") < 45).then(pl.lit("35–44"))
            .when(pl.col("age") < 55).then(pl.lit("45–54"))
            .when(pl.col("age").is_not_null()).then(pl.lit("55+"))
            .otherwise(pl.lit("Unknown"))
            .alias("age_band")
        )
    )
