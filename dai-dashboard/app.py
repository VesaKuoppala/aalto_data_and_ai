"""Sales dashboard for the dai-dashboard transaction data.

Run (from this folder, inside WSL):
    pip install streamlit polars plotly
    streamlit run app.py
then open http://localhost:8501 in your Windows browser.

Definitions used throughout:
  - Net revenue   = line_total_eur - line_vat_eur   (line_total_eur includes VAT)
  - Gross revenue = line_total_eur                  (incl. VAT, excl. shipping)
  - Cost          = quantity * unit_cost_eur
  - Gross margin  = net revenue - cost
  - Only orders whose status is selected under "Statuses counted as sales" are
    counted (default: Delivered, Shipped, Processing).
"""

import sys
from datetime import date
from pathlib import Path

import plotly.express as px
import plotly.graph_objects as go
import polars as pl
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
from combine_transactions import DEFAULT_FOLDERS, combine_parquet, find_parquet_files  # noqa: E402

DATA_DIR = APP_DIR / "data"
SALES_STATUSES = ["Delivered", "Shipped", "Processing"]
TOP_N = 10

st.set_page_config(page_title="Sales dashboard", page_icon="📈", layout="wide")


# ----------------------------------------------------------------- data load

def _file_signature() -> tuple:
    """File names + modification times, so the cache refreshes when data changes."""
    files = find_parquet_files([f for f in DEFAULT_FOLDERS if f.is_dir()])
    files += [DATA_DIR / "customers.parquet", DATA_DIR / "inventory.parquet"]
    return tuple((str(f), f.stat().st_mtime) for f in files if f.exists())


@st.cache_data(show_spinner="Loading data…")
def load_data(_signature: tuple) -> pl.DataFrame:
    files = find_parquet_files([f for f in DEFAULT_FOLDERS if f.is_dir()])
    tx = combine_parquet(files)

    customers = pl.read_parquet(DATA_DIR / "customers.parquet").select(
        "customer_id",
        "age",
        "city",
        pl.col("country").alias("customer_country"),
        "preferred_language",
        pl.col("loyalty_tier").fill_null("Non-member"),
        "lifetime_spend_eur",
        "total_orders",
    )
    inventory = pl.read_parquet(DATA_DIR / "inventory.parquet").select(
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


df_all = load_data(_file_signature())

# ------------------------------------------------------------------ sidebar

st.sidebar.header("Filters")

min_d, max_d = df_all["date"].min(), df_all["date"].max()
picked = st.sidebar.date_input("Date range", value=(min_d, max_d), min_value=min_d, max_value=max_d)
start, end = (picked[0], picked[-1]) if isinstance(picked, tuple) and picked else (min_d, max_d)


def multiselect(label: str, col: str) -> list[str]:
    options = sorted(df_all[col].drop_nulls().unique().to_list())
    return st.sidebar.multiselect(label, options, placeholder="All")


shows = multiselect("Show", "show")
categories = multiselect("Category", "category")
countries = multiselect("Shipping country", "shipping_country")
channels = multiselect("Sales channel", "sales_channel")
tiers = multiselect("Loyalty tier", "loyalty_tier")

st.sidebar.divider()
statuses = st.sidebar.multiselect(
    "Statuses counted as sales",
    sorted(df_all["order_status"].unique().to_list()),
    default=SALES_STATUSES,
    help="Cancelled, Returned and Awaiting Payment orders are excluded by default.",
)
revenue_basis = st.sidebar.radio("Revenue", ["Net (excl. VAT)", "Gross (incl. VAT)"])
REV = "net_revenue" if revenue_basis.startswith("Net") else "line_total_eur"

# Everything except the status filter - used for cancellation/return rates.
scope = df_all.filter(pl.col("date").is_between(start, end))
for col, values in [("show", shows), ("category", categories), ("shipping_country", countries),
                    ("sales_channel", channels), ("loyalty_tier", tiers)]:
    if values:
        scope = scope.filter(pl.col(col).is_in(values))
sales = scope.filter(pl.col("order_status").is_in(statuses))


def eur(x) -> str:
    return "–" if x is None else f"€{x:,.0f}"


# ------------------------------------------------------------------- header

st.title("Sales dashboard")
st.caption(
    f"{start:%d.%m.%Y} – {end:%d.%m.%Y} · {revenue_basis.lower()} · "
    f"statuses: {', '.join(statuses) or 'none'}"
)

if sales.is_empty():
    st.warning("No sales match the current filters.")
    st.stop()

# --------------------------------------------------------------------- KPIs

revenue = sales[REV].sum()
net = sales["net_revenue"].sum()
margin = sales["margin"].sum()
orders = sales["order_id"].n_unique()
customers_n = sales["customer_id"].n_unique()
units = sales["quantity"].sum()

order_status = scope.group_by("order_id").agg(pl.col("order_status").first())
n_scope_orders = max(order_status.height, 1)
cancel_rate = order_status.filter(pl.col("order_status") == "Cancelled").height / n_scope_orders
return_rate = order_status.filter(pl.col("order_status") == "Returned").height / n_scope_orders
member_share = sales.filter(pl.col("loyalty_tier") != "Non-member")[REV].sum() / revenue if revenue else 0

k = st.columns(4)
k[0].metric("Revenue", eur(revenue))
k[1].metric("Gross margin", f"{eur(margin)} ({margin / net:.0%})" if net else eur(margin),
            help="Net revenue minus quantity × unit cost; % of net revenue.")
k[2].metric("Orders", f"{orders:,}")
k[3].metric("Average order value", eur(revenue / orders))
k = st.columns(4)
k[0].metric("Units sold", f"{units:,}")
k[1].metric("Customers", f"{customers_n:,}")
k[2].metric("Members' share of revenue", f"{member_share:.0%}")
k[3].metric("Cancelled / returned orders", f"{cancel_rate:.1%} / {return_rate:.1%}",
            help="Share of all orders in the selected period and filters, regardless of the status filter.")

# -------------------------------------------------------------- daily trend

st.subheader("Daily revenue")
daily = (
    sales.group_by("date")
    .agg(pl.col(REV).sum().alias("revenue"), pl.col("margin").sum(), pl.col("order_id").n_unique().alias("orders"))
    .sort("date")
)
fig = go.Figure()
fig.add_bar(x=daily["date"].to_list(), y=daily["revenue"].to_list(), name="Revenue",
            hovertemplate="%{x|%a %d.%m}<br>€%{y:,.0f}<extra>Revenue</extra>")
fig.add_scatter(x=daily["date"].to_list(), y=daily["margin"].to_list(), name="Gross margin", mode="lines+markers",
                hovertemplate="%{x|%a %d.%m}<br>€%{y:,.0f}<extra>Gross margin</extra>")
fig.add_scatter(x=daily["date"].to_list(), y=daily["orders"].to_list(), name="Orders", yaxis="y2",
                mode="lines", line=dict(dash="dot"),
                hovertemplate="%{x|%a %d.%m}<br>%{y:,} orders<extra></extra>")
fig.update_layout(
    height=380, margin=dict(t=10, b=10), legend=dict(orientation="h", y=1.08),
    yaxis=dict(title="€", tickformat=",.0f"),
    yaxis2=dict(title="Orders", overlaying="y", side="right", showgrid=False, rangemode="tozero"),
    xaxis=dict(tickformat="%a %d.%m", dtick="D1"),
)
st.plotly_chart(fig, width="stretch")

# ----------------------------------------------------- top shows/categories


def top_bar(group_col: str, title: str, n: int = TOP_N):
    top = (
        sales.group_by(group_col)
        .agg(pl.col(REV).sum().alias("revenue"), pl.col("margin").sum(), pl.col("net_revenue").sum(),
             pl.col("quantity").sum().alias("units"))
        .with_columns((pl.col("margin") / pl.col("net_revenue")).alias("margin_pct"))
        .sort("revenue", descending=True)
        .head(n)
    )
    fig = px.bar(
        top.to_pandas(), x="revenue", y=group_col, orientation="h",
        color="margin_pct", color_continuous_scale="Blues", range_color=(top["margin_pct"].min(), top["margin_pct"].max()),
        custom_data=["units", "margin_pct"], labels={"revenue": "€", group_col: "", "margin_pct": "Margin %"},
    )
    fig.update_traces(hovertemplate="%{y}<br>€%{x:,.0f}<br>%{customdata[0]:,} units"
                                    "<br>margin %{customdata[1]:.1%}<extra></extra>")
    fig.update_layout(title=title, height=400, margin=dict(t=40, b=10), yaxis=dict(autorange="reversed"),
                      coloraxis_colorbar=dict(tickformat=".0%"))
    return fig


c1, c2 = st.columns(2)
c1.plotly_chart(top_bar("show", f"Top {TOP_N} shows"), width="stretch")
c2.plotly_chart(top_bar("category", f"Top {TOP_N} categories"), width="stretch")
st.caption("Bar colour = gross margin % of net revenue.")

# ---------------------------------------------------------------- customers

st.subheader("Customers")
c1, c2 = st.columns(2)

tier_order = ["Admiral", "Captain", "Commander", "Ensign", "Non-member"]
by_tier = (
    sales.group_by("loyalty_tier")
    .agg(pl.col(REV).sum().alias("revenue"), pl.col("customer_id").n_unique().alias("customers"),
         pl.col("order_id").n_unique().alias("orders"))
    .with_columns((pl.col("revenue") / pl.col("orders")).alias("aov"))
)
fig = px.bar(by_tier.to_pandas(), x="loyalty_tier", y="revenue", custom_data=["customers", "aov"],
             category_orders={"loyalty_tier": tier_order}, labels={"loyalty_tier": "", "revenue": "€"},
             title="Revenue by loyalty tier")
fig.update_traces(hovertemplate="%{x}<br>€%{y:,.0f}<br>%{customdata[0]:,} customers"
                                "<br>AOV €%{customdata[1]:,.0f}<extra></extra>")
fig.update_layout(height=340, margin=dict(t=40, b=10))
c1.plotly_chart(fig, width="stretch")

by_age = sales.group_by("age_band").agg(pl.col(REV).sum().alias("revenue"),
                                        pl.col("customer_id").n_unique().alias("customers"))
fig = px.bar(by_age.to_pandas(), x="age_band", y="revenue", custom_data=["customers"],
             category_orders={"age_band": ["<25", "25–34", "35–44", "45–54", "55+", "Unknown"]},
             labels={"age_band": "", "revenue": "€"}, title="Revenue by customer age")
fig.update_traces(hovertemplate="%{x}<br>€%{y:,.0f}<br>%{customdata[0]:,} customers<extra></extra>")
fig.update_layout(height=340, margin=dict(t=40, b=10))
c2.plotly_chart(fig, width="stretch")

top_customers = (
    sales.group_by("customer_id")
    .agg(
        (pl.col("customer_first_name").first() + " " + pl.col("customer_last_name").first()).alias("customer"),
        pl.col("loyalty_tier").first(),
        pl.col("customer_country").first().alias("country"),
        pl.col("order_id").n_unique().alias("orders_in_period"),
        pl.col(REV).sum().alias("revenue_in_period"),
        pl.col("lifetime_spend_eur").first(),
    )
    .sort("revenue_in_period", descending=True)
    .head(TOP_N)
)
st.markdown(f"**Top {TOP_N} customers in period**")
st.dataframe(
    top_customers, hide_index=True, width="stretch",
    column_config={
        "customer_id": "Customer ID",
        "customer": "Name",
        "loyalty_tier": "Loyalty tier",
        "country": "Country",
        "revenue_in_period": st.column_config.NumberColumn("Revenue in period", format="€%.2f"),
        "lifetime_spend_eur": st.column_config.NumberColumn("Lifetime spend", format="€%.2f"),
        "orders_in_period": "Orders in period",
    },
)

# ---------------------------------------------------------------- inventory

st.subheader("Products & stock")
products = (
    sales.group_by("sku")
    .agg(
        pl.col("product_name").first(),
        pl.col("show").first(),
        pl.col("quantity").sum().alias("units_sold"),
        pl.col(REV).sum().alias("revenue"),
        pl.col("stock_quantity").first(),
        pl.col("reorder_level").first(),
        pl.col("product_status").first(),
    )
    .with_columns((pl.col("stock_quantity") <= pl.col("reorder_level")).alias("needs_reorder"))
    .sort("units_sold", descending=True)
)
bestsellers = products.head(50)
n_low = bestsellers["needs_reorder"].sum()

st.markdown("**Bestsellers by units** — flagged where stock is at or below the reorder level")
show_low_only = st.toggle(f"Only bestsellers needing reorder ({n_low} of top 50)")
table = bestsellers.filter(pl.col("needs_reorder")) if show_low_only else bestsellers.head(20)
st.dataframe(
    table, hide_index=True, width="stretch", height=420,
    column_config={
        "sku": "SKU",
        "product_name": "Product",
        "show": "Show",
        "revenue": st.column_config.NumberColumn("Revenue", format="€%.2f"),
        "units_sold": "Units sold",
        "stock_quantity": "In stock",
        "reorder_level": "Reorder level",
        "product_status": "Status",
        "needs_reorder": st.column_config.CheckboxColumn("Reorder?"),
    },
)

c1, c2 = st.columns(2)
by_status = (sales.group_by("product_status").agg(pl.col(REV).sum().alias("revenue"))
             .with_columns((pl.col("revenue") / pl.col("revenue").sum()).alias("share"))
             .sort("revenue", descending=True))
fig = px.bar(by_status.to_pandas(), x="revenue", y="product_status", orientation="h", text="share",
             labels={"revenue": "€", "product_status": ""}, title="Revenue by product status")
fig.update_traces(texttemplate="%{text:.1%}", textposition="outside", cliponaxis=False,
                  hovertemplate="%{y}<br>€%{x:,.0f}<extra></extra>")
fig.update_layout(height=300, margin=dict(t=40, b=10, r=40), yaxis=dict(autorange="reversed"))
c1.plotly_chart(fig, width="stretch")

by_sub = (sales.group_by("subcategory").agg(pl.col(REV).sum().alias("revenue"))
          .sort("revenue", descending=True).head(8))
fig = px.bar(by_sub.to_pandas(), x="revenue", y="subcategory", orientation="h",
             labels={"revenue": "€", "subcategory": ""}, title="Top subcategories")
fig.update_traces(hovertemplate="%{y}<br>€%{x:,.0f}<extra></extra>")
fig.update_layout(height=300, margin=dict(t=40, b=10), yaxis=dict(autorange="reversed"))
c2.plotly_chart(fig, width="stretch")

st.caption(
    f"Data: {df_all.height:,} transaction lines from {df_all['date'].min():%d.%m.} to "
    f"{df_all['date'].max():%d.%m.%Y}, joined to customers and inventory on customer_id and sku."
)
