
import sqlite3
import requests
import time
import sys
import pandas as pd
from pathlib import Path
from datetime import datetime
import sys

# --------------------------------------------------
# PATHS
# --------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent.parent

DB_PATH = PROJECT_DIR / "database" / "mutual_fund_database.db"
FAILED_FILE = PROJECT_DIR / "exports" / "failed_funds.csv"

FAILED_FILE.parent.mkdir(exist_ok=True)

BASE_URL = "https://groww.in/v1/api/data/mf/web/v6/scheme/search/"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "x-app-id": "growwWeb",
    "x-device-type": "desktop",
    "x-platform": "web"
}


# --------------------------------------------------
# SECURITY IDENTIFIER
# --------------------------------------------------

import re

def normalize(value):
    if value is None:
        return ""

    value = str(value).strip().lower()
    value = re.sub(r"\s+", " ", value)

    return value


def make_security_key(holding):

    stock_search_id = normalize(holding.get("stock_search_id"))
    nature = normalize(holding.get("nature_name"))
    instrument = normalize(holding.get("instrument_name"))

    if stock_search_id:
        return f"groww|{stock_search_id}|{nature}|{instrument}"

    company = normalize(holding.get("company_name"))

    return f"fallback|{company}|{nature}|{instrument}"



# --------------------------------------------------
# FAILURE RECORDING
# --------------------------------------------------

def save_failure(scheme_code, fund_slug, reason):

    new_record = pd.DataFrame([{
        "scheme_code": scheme_code,
        "fund_slug": fund_slug,
        "error_reason": str(reason),
        "attempt_time": datetime.now().isoformat()
    }])

    if FAILED_FILE.exists():
        old_records = pd.read_csv(
            FAILED_FILE,
            dtype={"scheme_code": "string"}
        )

        # Keep the latest failure for each fund
        old_records = old_records[
            old_records["scheme_code"] != str(scheme_code)
        ]

        records = pd.concat(
            [old_records, new_record],
            ignore_index=True
        )
    else:
        records = new_record

    records.to_csv(FAILED_FILE, index=False)


def remove_failure(scheme_code):

    if not FAILED_FILE.exists():
        return

    records = pd.read_csv(
        FAILED_FILE,
        dtype={"scheme_code": "string"}
    )

    records = records[
        records["scheme_code"] != str(scheme_code)
    ]

    records.to_csv(FAILED_FILE, index=False)


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    if len(sys.argv) != 2:
        print("Usage: python scripts/04_fetch_holdings.py 5")
        print("       python scripts/04_fetch_holdings.py 10")
        print("       python scripts/04_fetch_holdings.py all")
        return

    argument = sys.argv[1].lower()

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    cursor = conn.cursor()

    cursor.execute("""
        SELECT scheme_code, fund_slug
        FROM fund_master
        WHERE fund_slug IS NOT NULL
        ORDER BY scheme_code
    """)

    funds = cursor.fetchall()

    if argument != "all":

        try:
            limit = int(argument)

            if limit <= 0:
                raise ValueError

            funds = funds[:limit]

        except ValueError:
            print("Enter a positive number or 'all'.")
            conn.close()
            return

    total = len(funds)

    print(f"\nFunds selected: {total}\n")

    successful = 0
    failed = 0
    start_time = time.time()

    session = requests.Session()
    session.headers.update(HEADERS)

    for i, (scheme_code, fund_slug) in enumerate(funds, start=1):

        try:

            for attempt in range(3):
                try:
                    response = session.get(
                        BASE_URL + fund_slug,
                        timeout=30
                    )
                    response.raise_for_status()
                    data = response.json()
                    break

                except (requests.RequestException, ValueError):
                    if attempt == 2:
                        raise

                    time.sleep(2 ** (attempt + 1))

            holdings = data.get("holdings", [])

            if not holdings:
                raise ValueError("No holdings returned")

            portfolio_dates = {
                h.get("portfolio_date")
                for h in holdings
                if h.get("portfolio_date")
            }

            if len(portfolio_dates) != 1:
                raise ValueError(
                    f"Unexpected portfolio dates: {portfolio_dates}"
                )

            for holding in holdings:

                security_key = make_security_key(holding)

                cursor.execute("""
                    INSERT INTO security_master (
                        security_key,
                        stock_search_id,
                        company_name,
                        instrument_name,
                        nature_name,
                        sector_name
                    )
                    VALUES (?, ?, ?, ?, ?, ?)

                    ON CONFLICT(security_key) DO UPDATE SET
                        company_name = excluded.company_name,
                        instrument_name = excluded.instrument_name,
                        nature_name = excluded.nature_name,
                        sector_name = excluded.sector_name
                """, (
                    security_key,
                    holding.get("stock_search_id"),
                    holding.get("company_name") or security_key,
                    holding.get("instrument_name"),
                    holding.get("nature_name"),
                    holding.get("sector_name")
                ))

                cursor.execute("""
                    INSERT INTO fund_holdings (
                        scheme_code,
                        security_key,
                        portfolio_date,
                        corpus_per,
                        market_value,
                        market_cap,
                        rating
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)

                    ON CONFLICT(
                        scheme_code,
                        security_key,
                        portfolio_date
                    ) DO UPDATE SET
                        corpus_per = excluded.corpus_per,
                        market_value = excluded.market_value,
                        market_cap = excluded.market_cap,
                        rating = excluded.rating
                """, (
                    scheme_code,
                    security_key,
                    holding.get("portfolio_date"),
                    holding.get("corpus_per"),
                    holding.get("market_value"),
                    holding.get("market_cap"),
                    holding.get("rating")
                ))

            conn.commit()

            successful += 1
            remove_failure(scheme_code)

        except Exception as e:

            conn.rollback()

            failed += 1

            save_failure(
                scheme_code,
                fund_slug,
                e
            )

            print(
                f"\nFailed: {fund_slug} | {e}"
            )

        # Progress
        elapsed = time.time() - start_time
        average_time = elapsed / i
        remaining = average_time * (total - i)

        print(
            f"\rProgress: {i}/{total} "
            f"({i/total*100:.1f}%)"
            f" | Success: {successful}"
            f" | Failed: {failed}"
            f" | Elapsed: {elapsed/60:.1f} min"
            f" | ETA: {remaining/60:.1f} min",
            end="",
            flush=True
        )

        time.sleep(0.3)

    session.close()
    conn.close()

    total_time = time.time() - start_time

    print("\n\nScraping completed.")
    print(f"Successful: {successful}")
    print(f"Failed: {failed}")
    print(f"Total time: {total_time/60:.2f} minutes")
    print(f"Failure file: {FAILED_FILE}")
    if failed > 0:
        print("\nERROR: Holdings collection was incomplete.")
        sys.exit(1)


if __name__ == "__main__":
    main()
