"""Data exploration page: profile, filter, chart and pivot any of the datasets.

Opens from the sidebar navigation when running `streamlit run app.py`.
"""

import sys
from pathlib import Path

import plotly.express as px
import polars as pl
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from data_loader import (  # noqa: E402
    PII_COLUMNS, file_signature, load_customers, load_data, load_inventory, load_transactions,
)

st.set_page_config(page_title="Data exploration", page_icon="🔎", layout="wide")

MAX_CATEGORIES = 30      # max distinct values shown in a chart / filter dropdown
MAX_TABLE_ROWS = 5_000   # rows rendered in the data table (download has everything)

# ----------------------------------------------------------------- datasets

sig = file_signature()
DATASETS = {
    "Transactions (enriched)": (load_data, "Transaction lines joined to customers and inventory, "
                                           "with net revenue, cost, margin, date and age band."),
    "Transactions (raw)": (load_transactions, "All daily transaction files combined, as delivered."),
    "Customers": (load_customers, "One row per customer."),
    "Inventory": (load_inventory, "One row per SKU."),
}

st.sidebar.header("Dataset")
dataset_name = st.sidebar.selectbox("Dataset", list(DATASETS), label_visibility="collapsed")
loader, description = DATASETS[dataset_name]
df_full = loader(sig)

hide_pii = st.sidebar.toggle("Hide personal data columns", value=True,
                             help="Names, emails, phone numbers, addresses, postcodes, card digits.")
if hide_pii:
    df_full = df_full.drop([c for c in df_full.columns if c in PII_COLUMNS])


def is_numeric(dtype: pl.DataType) -> bool:
    return dtype.is_numeric()


def is_temporal(dtype: pl.DataType) -> bool:
    return dtype.is_temporal()


def numeric_cols(df: pl.DataFrame) -> list[str]:
    return [c for c, t in df.schema.items() if is_numeric(t)]


def categorical_cols(df: pl.DataFrame) -> list[str]:
    return [c for c, t in df.schema.items() if t in (pl.String, pl.Boolean, pl.Categorical)]


def temporal_cols(df: pl.DataFrame) -> list[str]:
    return [c for c, t in df.schema.items() if is_temporal(t)]


# ------------------------------------------------------------------ filters

st.sidebar.header("Filters")
filter_cols = st.sidebar.multiselect("Filter on columns", df_full.columns, placeholder="Pick columns…")

df = df_full
for col in filter_cols:
    dtype = df_full.schema[col]
    series = df_full[col]
    key = f"flt_{dataset_name}_{col}"
    if dtype == pl.Boolean:
        choice = st.sidebar.radio(col, ["All", "True", "False"], horizontal=True, key=key)
        if choice != "All":
            df = df.filter(pl.col(col) == (choice == "True"))
    elif is_numeric(dtype):
        lo, hi = series.min(), series.max()
        if lo is None or lo == hi:
            st.sidebar.caption(f"{col}: single value, nothing to filter")
            continue
        is_int = dtype.is_integer()
        lo, hi = (int(lo), int(hi)) if is_int else (float(lo), float(hi))
        picked = st.sidebar.slider(col, lo, hi, (lo, hi), key=key)
        if picked != (lo, hi):
            df = df.filter(pl.col(col).is_between(*picked))
    elif is_temporal(dtype):
        dates = series.cast(pl.Date) if dtype != pl.Date else series
        lo, hi = dates.min(), dates.max()
        picked = st.sidebar.date_input(col, (lo, hi), min_value=lo, max_value=hi, key=key)
        if isinstance(picked, tuple) and len(picked) == 2:
            df = df.filter(pl.col(col).cast(pl.Date).is_between(*picked))
    else:
        n_unique = series.n_unique()
        if n_unique <= 500:
            options = sorted(series.drop_nulls().unique().cast(pl.String).to_list())
            picked = st.sidebar.multiselect(col, options, placeholder="All", key=key)
            if picked:
                df = df.filter(pl.col(col).cast(pl.String).is_in(picked))
        else:
            text = st.sidebar.text_input(f"{col} contains", key=key,
                                         help=f"{n_unique:,} distinct values — case-insensitive text match.")
            if text:
                df = df.filter(pl.col(col).cast(pl.String).str.to_lowercase()
                               .str.contains(text.lower(), literal=True))

# ------------------------------------------------------------------- header

st.title("Data exploration")
st.caption(description)

k = st.columns(4)
k[0].metric("Rows", f"{df.height:,}", delta=None if df.height == df_full.height
            else f"{df.height / df_full.height:.0%} of {df_full.height:,}", delta_color="off")
k[1].metric("Columns", df.width)
k[2].metric("Missing cells", f"{sum(df.null_count().row(0)) / max(df.height * df.width, 1):.1%}")
k[3].metric("Duplicate rows", f"{df.height - df.unique().height:,}")

if df.is_empty():
    st.warning("No rows match the current filters.")
    st.stop()

tab_data, tab_profile, tab_column, tab_chart, tab_pivot, tab_corr = st.tabs(
    ["Data", "Column profile", "Column deep dive", "Chart builder", "Pivot table", "Correlations"]
)

# --------------------------------------------------------------------- data

with tab_data:
    c1, c2 = st.columns([3, 1])
    shown_cols = c1.multiselect("Columns", df.columns, placeholder="All columns")
    sort_col = c2.selectbox("Sort by", ["(none)"] + df.columns)
    view = df.select(shown_cols) if shown_cols else df
    if sort_col != "(none)":
        desc = c2.toggle("Descending", value=True)
        view = view.sort(sort_col, descending=desc, nulls_last=True)
    if view.height > MAX_TABLE_ROWS:
        st.caption(f"Showing the first {MAX_TABLE_ROWS:,} of {view.height:,} rows. "
                   "The download includes all rows.")
    st.dataframe(view.head(MAX_TABLE_ROWS), hide_index=True, width="stretch", height=520)
    st.download_button("Download as CSV", view.write_csv().encode("utf-8"),
                       file_name=f"{dataset_name.split(' ')[0].lower()}_filtered.csv", mime="text/csv")

# ------------------------------------------------------------------ profile


@st.cache_data(show_spinner=False)
def profile(_df: pl.DataFrame, _key: tuple) -> pl.DataFrame:
    rows = []
    n = max(_df.height, 1)
    for col, dtype in _df.schema.items():
        s = _df[col]
        nulls = s.null_count()
        non_null = s.drop_nulls()
        row = {
            "column": col,
            "type": str(dtype),
            "missing": nulls,
            "missing_pct": nulls / n,
            "unique": s.n_unique(),
            "min": None, "max": None, "mean": None, "median": None, "std": None,
            "most_common": None,
        }
        if is_numeric(dtype) and not non_null.is_empty():
            row.update(min=float(non_null.min()), max=float(non_null.max()),
                       mean=float(non_null.mean()), median=float(non_null.median()),
                       std=float(non_null.std()) if non_null.len() > 1 else None)
        elif is_temporal(dtype) and not non_null.is_empty():
            row.update(min=None, max=None)
            row["most_common"] = f"{non_null.min()} → {non_null.max()}"
        if not is_temporal(dtype) and not non_null.is_empty():
            vc = non_null.value_counts(sort=True).row(0)
            row["most_common"] = f"{vc[0]} ({vc[1] / n:.0%})"
        rows.append(row)
    return pl.DataFrame(rows, infer_schema_length=None)


with tab_profile:
    prof = profile(df, (dataset_name, hide_pii, df.height, tuple(filter_cols), str(df.head(1).rows())))
    st.dataframe(
        prof, hide_index=True, width="stretch", height=min(40 + 35 * prof.height, 800),
        column_config={
            "column": "Column",
            "type": "Type",
            "missing": "Missing",
            "missing_pct": st.column_config.ProgressColumn("Missing %", format="percent", min_value=0, max_value=1),
            "unique": "Distinct",
            "min": st.column_config.NumberColumn("Min", format="%.2f"),
            "max": st.column_config.NumberColumn("Max", format="%.2f"),
            "mean": st.column_config.NumberColumn("Mean", format="%.2f"),
            "median": st.column_config.NumberColumn("Median", format="%.2f"),
            "std": st.column_config.NumberColumn("Std dev", format="%.2f"),
            "most_common": "Most common (share) / date range",
        },
    )

# -------------------------------------------------------------- deep dive

with tab_column:
    col = st.selectbox("Column", df.columns, key="deep_col")
    s = df[col]
    dtype = df.schema[col]
    c1, c2 = st.columns([1, 2])
    with c1:
        st.metric("Distinct values", f"{s.n_unique():,}")
        st.metric("Missing", f"{s.null_count():,} ({s.null_count() / df.height:.1%})")
        if is_numeric(dtype):
            q = s.drop_nulls()
            stats = pl.DataFrame({
                "statistic": ["min", "5%", "25%", "median", "75%", "95%", "max", "mean", "std dev", "sum"],
                "value": [q.min(), q.quantile(0.05), q.quantile(0.25), q.median(), q.quantile(0.75),
                          q.quantile(0.95), q.max(), q.mean(), q.std(), q.sum()],
            }, strict=False)
            st.dataframe(stats, hide_index=True, width="stretch",
                         column_config={"value": st.column_config.NumberColumn(format="%.2f")})
    with c2:
        if is_numeric(dtype):
            bins = st.slider("Bins", 5, 100, 30, key="deep_bins")
            log_y = st.toggle("Log scale", value=False, key="deep_log")
            fig = px.histogram(s.drop_nulls().to_frame().to_pandas(), x=col, nbins=bins, marginal="box",
                               log_y=log_y)
            fig.update_layout(height=420, margin=dict(t=10, b=10), bargap=0.05)
            st.plotly_chart(fig, width="stretch")
        elif is_temporal(dtype):
            grain = st.radio("Granularity", ["hour", "day", "week"], index=1, horizontal=True)
            every = {"hour": "1h", "day": "1d", "week": "1w"}[grain]
            src = s.drop_nulls().to_frame()
            if dtype == pl.Date:
                src = src.with_columns(pl.col(col).cast(pl.Datetime))
            counts = src.group_by_dynamic(col, every=every).agg(pl.len().alias("rows"))
            fig = px.bar(counts.to_pandas(), x=col, y="rows")
            fig.update_layout(height=420, margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch")
            if dtype == pl.Datetime or dtype.base_type() == pl.Datetime:
                st.markdown("**Rows by weekday and hour**")
                heat = (s.drop_nulls().to_frame()
                        .select(pl.col(col).dt.weekday().alias("weekday"), pl.col(col).dt.hour().alias("hour"))
                        .group_by("weekday", "hour").len().sort("weekday", "hour"))
                fig = px.density_heatmap(heat.to_pandas(), x="hour", y="weekday", z="len", nbinsx=24, nbinsy=7,
                                         color_continuous_scale="Blues", labels={"len": "rows"})
                fig.update_layout(height=320, margin=dict(t=10, b=10),
                                  yaxis=dict(tickvals=list(range(1, 8)),
                                             ticktext=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
                                             autorange="reversed"))
                st.plotly_chart(fig, width="stretch")
        else:
            vc = (s.cast(pl.String).fill_null("(missing)").value_counts(sort=True, name="rows")
                  .with_columns((pl.col("rows") / df.height).alias("share")))
            top_n = vc.height
            if vc.height > 10:
                upper = min(MAX_CATEGORIES * 2, vc.height)
                top_n = st.slider("Show top", min_value=5, max_value=upper, value=min(20, upper),
                                  key=f"deep_topn_{col}")
            top = vc.head(top_n)
            fig = px.bar(top.to_pandas(), x="rows", y=col, orientation="h", text="share")
            fig.update_traces(texttemplate="%{text:.1%}", textposition="outside", cliponaxis=False)
            fig.update_layout(height=max(300, 24 * top.height + 60), margin=dict(t=10, b=10, r=50),
                              yaxis=dict(autorange="reversed", title=""))
            st.plotly_chart(fig, width="stretch")
            if vc.height > top_n:
                st.caption(f"{vc.height - top_n:,} more values not shown.")

# ------------------------------------------------------------ chart builder

AGGS = {
    "sum": lambda c: pl.col(c).sum(),
    "mean": lambda c: pl.col(c).mean(),
    "median": lambda c: pl.col(c).median(),
    "min": lambda c: pl.col(c).min(),
    "max": lambda c: pl.col(c).max(),
    "count distinct": lambda c: pl.col(c).n_unique(),
}


def cap_categories(frame: pl.DataFrame, col: str, by: str | None = None) -> pl.DataFrame:
    """Keep the most frequent MAX_CATEGORIES values of a text column, lump the rest into 'Other'."""
    if col is None or not frame.schema[col] in (pl.String, pl.Categorical, pl.Boolean):
        return frame
    frame = frame.with_columns(pl.col(col).cast(pl.String).fill_null("(missing)"))
    if frame[col].n_unique() <= MAX_CATEGORIES:
        return frame
    keep = frame[col].value_counts(sort=True).head(MAX_CATEGORIES - 1)[col]
    return frame.with_columns(pl.when(pl.col(col).is_in(keep.implode())).then(pl.col(col))
                              .otherwise(pl.lit("Other")).alias(col))


with tab_chart:
    nums, cats, temps = numeric_cols(df), categorical_cols(df), temporal_cols(df)
    c = st.columns(5)
    chart_type = c[0].selectbox("Chart", ["Bar", "Line", "Scatter", "Box", "Histogram"])
    none = "(none)"

    if chart_type in ("Bar", "Line"):
        x = c[1].selectbox("X axis", temps + cats + nums if chart_type == "Line" else cats + temps + nums)
        y = c[2].selectbox("Y value", ["(row count)"] + nums)
        agg = c[3].selectbox("Aggregation", list(AGGS), key="chart_agg", disabled=y == "(row count)")
        color = c[4].selectbox("Colour by", [none] + [col for col in cats if col != x])
        color = None if color == none else color

        frame = df
        if x in temps:
            grain = st.radio("Time grain", ["as is", "hour", "day", "week"], index=2, horizontal=True)
            if grain != "as is":
                frame = frame.with_columns(pl.col(x).cast(pl.Datetime).dt.truncate(
                    {"hour": "1h", "day": "1d", "week": "1w"}[grain]))
        frame = cap_categories(cap_categories(frame, x), color)
        keys = [x] + ([color] if color else [])
        value = pl.len().alias("value") if y == "(row count)" else AGGS[agg](y).alias("value")
        grouped = frame.group_by(keys).agg(value)
        grouped = grouped.sort(x) if x in temps or x in nums else grouped.sort("value", descending=True)
        y_label = "rows" if y == "(row count)" else f"{agg} of {y}"
        plot = px.bar if chart_type == "Bar" else px.line
        fig = plot(grouped.to_pandas(), x=x, y="value", color=color, labels={"value": y_label},
                   **({"markers": True} if chart_type == "Line" else {}))
        if chart_type == "Bar" and x in cats:
            fig.update_layout(xaxis=dict(categoryorder="total descending"))

    elif chart_type == "Scatter":
        if len(nums) < 2:
            st.info("This dataset needs at least two numeric columns for a scatter plot.")
            st.stop()
        x = c[1].selectbox("X axis", nums)
        y = c[2].selectbox("Y axis", nums, index=1)
        color = c[3].selectbox("Colour by", [none] + cats + nums)
        size = c[4].selectbox("Size by", [none] + nums)
        color = None if color == none else color
        size = None if size == none else size
        frame = cap_categories(df, color) if color in cats else df
        sample = frame.sample(min(frame.height, 5_000), seed=0) if frame.height > 5_000 else frame
        if sample.height < frame.height:
            st.caption(f"Plotting a random sample of {sample.height:,} of {frame.height:,} rows.")
        trend = "ols" if st.toggle("Trend line", value=False) else None
        try:
            fig = px.scatter(sample.to_pandas(), x=x, y=y, color=color, size=size, opacity=0.6,
                             trendline=trend)
        except ModuleNotFoundError:
            st.caption("Trend line needs `statsmodels` (pip install statsmodels).")
            fig = px.scatter(sample.to_pandas(), x=x, y=y, color=color, size=size, opacity=0.6)

    elif chart_type == "Box":
        y = c[1].selectbox("Value", nums)
        x = c[2].selectbox("Group by", [none] + cats)
        x = None if x == none else x
        points = c[3].selectbox("Points", ["outliers", "all", "none"])
        frame = cap_categories(df, x) if x else df
        fig = px.box(frame.to_pandas(), x=x, y=y, points=False if points == "none" else points)

    else:  # Histogram
        x = c[1].selectbox("Value", nums + temps)
        color = c[2].selectbox("Colour by", [none] + cats)
        color = None if color == none else color
        bins = c[3].slider("Bins", 5, 100, 30, key="chart_bins")
        norm = c[4].selectbox("Show as", ["count", "percent"])
        frame = cap_categories(df, color) if color else df
        fig = px.histogram(frame.to_pandas(), x=x, color=color, nbins=bins,
                           histnorm=None if norm == "count" else "percent", barmode="overlay", opacity=0.75)

    fig.update_layout(height=500, margin=dict(t=20, b=10), legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")

# -------------------------------------------------------------------- pivot

with tab_pivot:
    nums, groupable = numeric_cols(df), categorical_cols(df) + temporal_cols(df)
    c = st.columns(4)
    rows = c[0].multiselect("Rows", groupable, default=groupable[:1], max_selections=3)
    cols = c[1].selectbox("Columns", ["(none)"] + [g for g in groupable if g not in rows])
    val = c[2].selectbox("Value", ["(row count)"] + nums)
    agg = c[3].selectbox("Aggregation", list(AGGS), key="pivot_agg", disabled=val == "(row count)")

    if not rows:
        st.info("Pick at least one column for the rows.")
    else:
        frame = df.with_columns([pl.col(r).cast(pl.String).fill_null("(missing)") for r in rows])
        value_expr = pl.len().alias("value") if val == "(row count)" else AGGS[agg](val).alias("value")
        if cols == "(none)":
            pivot = frame.group_by(rows).agg(value_expr).sort("value", descending=True)
        else:
            frame = cap_categories(frame, cols)
            long = frame.group_by(rows + [cols]).agg(value_expr)
            pivot = long.pivot(on=cols, index=rows, values="value", sort_columns=True)
            value_cols = [c_ for c_ in pivot.columns if c_ not in rows]
            if agg in ("sum", "count distinct") or val == "(row count)":
                pivot = pivot.with_columns(pl.sum_horizontal(value_cols).alias("Total"))
                pivot = pivot.sort("Total", descending=True)
            else:
                pivot = pivot.sort(rows)
        too_big = pivot.height * pivot.width > 50_000
        heatmap = st.toggle("Colour cells as heatmap", value=cols != "(none)" and not too_big, disabled=too_big,
                            help="Available for pivots up to 50,000 cells." if too_big else None)
        styled = None
        if heatmap:
            value_cols = [c_ for c_ in pivot.columns if c_ not in rows and c_ != "Total"]
            try:  # background_gradient needs matplotlib
                styled = (pivot.to_pandas().style
                          .background_gradient(cmap="Blues", subset=value_cols, axis=None)
                          .format(precision=2, thousands=" ", na_rep="–"))
                styled.to_html()
            except ImportError:
                styled = None
                st.caption("Heatmap colouring needs `matplotlib` (pip install matplotlib).")
        if styled is not None:
            st.dataframe(styled, hide_index=True, width="stretch", height=520)
        else:
            st.dataframe(pivot, hide_index=True, width="stretch", height=520)
        st.caption(f"{pivot.height:,} rows")
        st.download_button("Download pivot as CSV", pivot.write_csv().encode("utf-8"),
                           file_name="pivot.csv", mime="text/csv")

# ------------------------------------------------------------- correlations

with tab_corr:
    nums = [c_ for c_ in numeric_cols(df) if df[c_].n_unique() > 1]
    if len(nums) < 2:
        st.info("Need at least two numeric columns with more than one distinct value.")
    else:
        picked = st.multiselect("Numeric columns", nums, default=nums[:15])
        method = st.radio("Method", ["pearson", "spearman"], horizontal=True,
                          help="Spearman uses ranks, so it's less sensitive to outliers and non-linear trends.")
        if len(picked) >= 2:
            pdf = df.select(picked).to_pandas()
            corr = pdf.corr(method=method)
            fig = px.imshow(corr, text_auto=".2f", color_continuous_scale="RdBu_r", zmin=-1, zmax=1,
                            aspect="auto")
            fig.update_layout(height=max(400, 32 * len(picked) + 120), margin=dict(t=10, b=10))
            st.plotly_chart(fig, width="stretch")

            pairs = (pl.from_pandas(corr.reset_index().rename(columns={"index": "a"}))
                     .unpivot(index="a", variable_name="b", value_name="r")
                     .filter(pl.col("a") < pl.col("b"))
                     .with_columns(pl.col("r").abs().alias("abs_r"))
                     .sort("abs_r", descending=True, nulls_last=True)
                     .head(10).drop("abs_r"))
            st.markdown("**Strongest pairs**")
            st.dataframe(pairs, hide_index=True,
                         column_config={"a": "Column A", "b": "Column B",
                                        "r": st.column_config.NumberColumn("Correlation", format="%.3f")})
