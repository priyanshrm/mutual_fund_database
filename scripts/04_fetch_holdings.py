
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

UNAVAILABLE_FILE = PROJECT_DIR / "exports" / "unavailable_holdings.csv"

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

def save_unavailable(scheme_code, fund_slug):

    new_record = pd.DataFrame([{
        "scheme_code": str(scheme_code),
        "fund_slug": fund_slug,
        "status": "NO_HOLDINGS_AVAILABLE",
        "attempt_time": datetime.now().isoformat()
    }])

    if UNAVAILABLE_FILE.exists():
        old_records = pd.read_csv(
            UNAVAILABLE_FILE,
            dtype={"scheme_code": "string"}
        )

        old_records = old_records[
            old_records["scheme_code"] != str(scheme_code)
        ]

        records = pd.concat(
            [old_records, new_record],
            ignore_index=True
        )
    else:
        records = new_record

    records.to_csv(UNAVAILABLE_FILE, index=False)


def remove_unavailable(scheme_code):

    if not UNAVAILABLE_FILE.exists():
        return

    records = pd.read_csv(
        UNAVAILABLE_FILE,
        dtype={"scheme_code": "string"}
    )

    records = records[
        records["scheme_code"] != str(scheme_code)
    ]

    records.to_csv(UNAVAILABLE_FILE, index=False)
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
    unavailable = 0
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
                    if response.status_code != 200:
                        raise requests.HTTPError(
                            f"Expected HTTP 200, received {response.status_code}",
                            response=response
                        )

                    data = response.json()
                    break

                except (requests.RequestException, ValueError):
                    if attempt == 2:
                        raise

                    time.sleep(2 ** (attempt + 1))

            if not isinstance(data, dict):
                raise ValueError("Invalid API response structure")

            api_scheme_code = str(data.get("scheme_code", ""))

            if api_scheme_code != str(scheme_code):
                raise ValueError(
                    f"Scheme code mismatch: expected {scheme_code}, "
                    f"received {api_scheme_code}"
                )

            if "holdings" not in data:
                raise ValueError("Missing holdings field in API response")

            holdings = data["holdings"]

            if not isinstance(holdings, list):
                raise ValueError("Invalid holdings format")

            if not holdings:

                conn.rollback()

                unavailable += 1

                save_unavailable(
                    scheme_code,
                    fund_slug
                )

                remove_failure(scheme_code)

                print(
                    f"\nUnavailable: {fund_slug} | No holdings returned"
                )

            else:

                portfolio_dates = {
                    h.get("portfolio_date")
                    for h in holdings
                    if isinstance(h, dict) and h.get("portfolio_date")
                }

                if (
                    len(portfolio_dates) != 1
                    or any(not isinstance(h, dict) for h in holdings)
                    or any(not h.get("portfolio_date") for h in holdings)
                ):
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
                remove_unavailable(scheme_code)

        except Exception as e:

            conn.rollback()

            failed += 1
            remove_unavailable(scheme_code)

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
            f" | Unavailable: {unavailable}"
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
    print(f"Unavailable: {unavailable}")
    print(f"Failed: {failed}")
    print(f"Total time: {total_time/60:.2f} minutes")
    print(f"Unavailable file: {UNAVAILABLE_FILE}")
    print(f"Failure file: {FAILED_FILE}")
    if failed > 0:
        print("\nERROR: Holdings collection was incomplete.")
        sys.exit(1)


if __name__ == "__main__":
    main()
