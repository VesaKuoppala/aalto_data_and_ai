import sys
import argparse
from pathlib import Path
import polars as pl

# Target type for every transaction column. Files disagree on some of these
# (numbers stored as text in some days, postcode/card_last4 stored as integers
# in others), so each file is cast to this schema before combining.
TRANSACTION_SCHEMA: dict[str, pl.DataType] = {
    "order_id": pl.String,
    "line_number": pl.Int32,
    "line_id": pl.String,
    "timestamp": pl.String,
    "sku": pl.String,
    "product_name": pl.String,
    "show": pl.String,
    "category": pl.String,
    "quantity": pl.Int32,
    "unit_price_eur": pl.Float64,
    "line_subtotal_eur": pl.Float64,
    "line_discount_eur": pl.Float64,
    "line_total_eur": pl.Float64,
    "vat_rate_pct": pl.Float64,
    "line_vat_eur": pl.Float64,
    "unit_cost_eur": pl.Float64,
    "line_status": pl.String,
    "order_items": pl.Int32,
    "order_units": pl.Int32,
    "order_items_total_eur": pl.Float64,
    "order_shipping_eur": pl.Float64,
    "order_total_eur": pl.Float64,
    "order_vat_eur": pl.Float64,
    "currency": pl.String,
    "promo_code": pl.String,
    "discount_pct": pl.Int32,
    "customer_id": pl.String,
    "customer_first_name": pl.String,
    "customer_last_name": pl.String,
    "customer_email": pl.String,
    "customer_phone": pl.String,
    "shipping_city": pl.String,
    "shipping_postcode": pl.String,   # an identifier, not a number
    "shipping_country": pl.String,
    "is_member": pl.String,
    "payment_method": pl.String,
    "card_brand": pl.String,
    "card_last4": pl.String,          # zero-padded to 4 digits below
    "payment_status": pl.String,
    "sales_channel": pl.String,
    "order_status": pl.String,
}

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_FOLDERS = [SCRIPT_DIR, SCRIPT_DIR / "data"]


def find_parquet_files(folders: list[Path]) -> list[Path]:
    files: dict[str, Path] = {}
    for folder in folders:
        for p in sorted(folder.glob("transactions_*.parquet")):
            if not p.is_file():
                continue
            if p.name in files:
                print(f"Warning: {p.name} found in both {files[p.name].parent} and "
                      f"{p.parent} - using the first one", file=sys.stderr)
                continue
            files[p.name] = p
    return sorted(files.values(), key=lambda p: p.name)


def cast_expr(col: str, source: pl.DataType, target: pl.DataType) -> pl.Expr:
    expr = pl.col(col)
    # Text -> integer: go via Float64 so values like "2.0" also parse.
    if source == pl.String and target.is_integer():
        expr = expr.str.strip_chars().cast(pl.Float64).cast(target)
    elif source == pl.String and target.is_numeric():
        expr = expr.str.strip_chars().cast(target)
    else:
        expr = expr.cast(target)
    if col == "card_last4":
        expr = expr.str.zfill(4)  # Int32 files dropped leading zeros (e.g. 10 -> "0010")
    return expr.alias(col)


def read_transactions(path: Path) -> pl.DataFrame:
    df = pl.read_parquet(path)
    exprs = []
    for col, target in TRANSACTION_SCHEMA.items():
        if col in df.columns:
            exprs.append(cast_expr(col, df.schema[col], target))
        else:
            print(f"Warning: {path.name} has no column '{col}' - filled with nulls",
                  file=sys.stderr)
            exprs.append(pl.lit(None, dtype=target).alias(col))
    extra = [c for c in df.columns if c not in TRANSACTION_SCHEMA]
    if extra:
        print(f"Warning: {path.name} has unexpected columns {extra} - kept as-is",
              file=sys.stderr)
    try:
        # strict casts: a value that isn't a valid number fails loudly here
        return df.select(exprs + [pl.col(c) for c in extra])
    except pl.exceptions.PolarsError as e:
        raise RuntimeError(f"Could not cast {path.name}: {e}") from e


def combine_parquet(files: list[Path]) -> pl.DataFrame:
    frames = [read_transactions(f) for f in files]
    # every frame now has the same types, so a strict diagonal concat is safe
    return pl.concat(frames, how="diagonal")


def main() -> int:

    p = argparse.ArgumentParser(description="Combine transaction parquet files into one Polars DataFrame.")
    p.add_argument("folders", nargs="*", type=Path, default=DEFAULT_FOLDERS,
                   help="Folders containing transaction parquet files "
                        "(default: this script's folder and its data subfolder).")
    p.add_argument("--out", type=Path, help="save the combined data (.parquet or .csv)")

    args = p.parse_args()

    folders = [f for f in args.folders if f.is_dir()]
    for f in args.folders:
        if not f.is_dir():
            print(f"Folder not found: {f}", file=sys.stderr)
    if not folders:
        return 1

    files = find_parquet_files(folders)
    if not files:
        print(f"No transactions_*.parquet files in {', '.join(map(str, folders))}", file=sys.stderr)
        return 1

    print(f"Reading {len(files)} file(s):")
    for f in files:
        print(f"  {f}")
    df = combine_parquet(files)

    print(f"Combined: {df.height:,} rows x {df.width} columns")
    print(df.schema)
    print(df.head())

    if args.out:
        if args.out.suffix.lower() == ".csv":
            df.write_csv(args.out)
        else:
            df.write_parquet(args.out)
        print(f"Saved to {args.out}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
