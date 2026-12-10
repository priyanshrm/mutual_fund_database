
import sqlite3
import pandas as pd
from pathlib import Path

# --------------------------------------------------
# PATHS
# --------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent.parent

CSV_PATH = PROJECT_DIR / "exports" / "groww_mutual_fund_universe.csv"
DB_PATH = PROJECT_DIR / "database" / "mutual_fund_database.db"

REQUIRED_COLUMNS = {"scheme_code", "id"}


def get_value(row, *columns):
    for column in columns:
        value = row.get(column)

        if value is not None and str(value).strip():
            return value

    return None


def to_number(value):
    try:
        return float(value) if value is not None else None
    except (ValueError, TypeError):
        return None


def main():

    if not CSV_PATH.exists():
        raise FileNotFoundError(f"CSV not found: {CSV_PATH}")

    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    df = pd.read_csv(
        CSV_PATH,
        dtype={"scheme_code": "string", "id": "string"}
    )

    if df.empty:
        raise ValueError("Fund universe CSV is empty.")

    missing_columns = REQUIRED_COLUMNS - set(df.columns)

    if missing_columns:
        raise ValueError(f"Missing columns: {missing_columns}")

    df["scheme_code"] = df["scheme_code"].str.strip()
    df["id"] = df["id"].str.strip()

    if df["scheme_code"].isna().any() or (df["scheme_code"] == "").any():
        raise ValueError("Missing or empty scheme codes detected.")

    if df["id"].isna().any() or (df["id"] == "").any():
        raise ValueError("Missing or empty fund identifiers detected.")

    if df["scheme_code"].duplicated().any():
        raise ValueError("Duplicate scheme codes detected.")

    records = []

    for _, row in df.iterrows():

        records.append((
            str(row["scheme_code"]),
            get_value(row, "fund_name", "scheme_name"),
            get_value(row, "fund_house", "amc"),
            get_value(row, "category"),
            get_value(row, "sub_category"),
            get_value(row, "plan_type"),
            get_value(row, "scheme_type"),
            to_number(get_value(row, "aum")),
            to_number(get_value(row, "nav")),
            to_number(get_value(row, "expense_ratio")),
            get_value(row, "risk"),
            str(row["id"])
        ))

    conn = sqlite3.connect(DB_PATH)

    try:

        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM fund_master")
        before_count = cursor.fetchone()[0]

        cursor.executemany("""
            INSERT INTO fund_master (
                scheme_code,
                fund_name,
                fund_house,
                category,
                sub_category,
                plan_type,
                scheme_type,
                aum,
                nav,
                expense_ratio,
                risk,
                fund_slug
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

            ON CONFLICT(scheme_code) DO UPDATE SET
                fund_name = excluded.fund_name,
                fund_house = excluded.fund_house,
                category = excluded.category,
                sub_category = excluded.sub_category,
                plan_type = excluded.plan_type,
                scheme_type = excluded.scheme_type,
                aum = excluded.aum,
                nav = excluded.nav,
                expense_ratio = excluded.expense_ratio,
                risk = excluded.risk,
                fund_slug = excluded.fund_slug
        """, records)

        cursor.execute("SELECT COUNT(*) FROM fund_master")
        after_count = cursor.fetchone()[0]

        conn.commit()

        print("Fund master updated successfully.")
        print(f"Records processed: {len(records)}")
        print(f"Funds before update: {before_count}")
        print(f"Funds after update: {after_count}")
        print(f"Net increase: {after_count - before_count}")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


if __name__ == "__main__":
    main()
