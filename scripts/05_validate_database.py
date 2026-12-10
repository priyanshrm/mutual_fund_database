import sqlite3
import sys
from pathlib import Path

DB_PATH = (
    Path(__file__).resolve().parents[1]
    / "database"
    / "mutual_fund_database.db"
)

def main():
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Database not found: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    errors = []

    # SQLite integrity
    result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        errors.append(f"SQLite integrity check failed: {result}")

    # Required tables and columns
    required = {
        "fund_master": {"scheme_code", "fund_name"},
        "security_master": {"security_key", "company_name"},
        "fund_holdings": {
            "scheme_code", "security_key",
            "portfolio_date", "corpus_per"
        },
    }

    tables = {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }

    for table, columns in required.items():
        if table not in tables:
            errors.append(f"Missing table: {table}")
            continue

        actual = {
            row[1] for row in conn.execute(
                f"PRAGMA table_info({table})"
            )
        }

        missing = columns - actual
        if missing:
            errors.append(f"{table}: missing columns {missing}")

    if errors:
        for error in errors:
            print("FAIL:", error)
        conn.close()
        sys.exit(1)

    # Record counts
    for table in required:
        count = conn.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]
        print(f"{table}: {count:,} records")

    # Required values
    checks = [
        (
            "Missing fund codes",
            "SELECT COUNT(*) FROM fund_master WHERE scheme_code IS NULL"
        ),
        (
            "Missing security keys",
            "SELECT COUNT(*) FROM security_master WHERE security_key IS NULL"
        ),
        (
            "Missing holding identifiers or weights",
            """SELECT COUNT(*) FROM fund_holdings
               WHERE scheme_code IS NULL
               OR security_key IS NULL
               OR portfolio_date IS NULL
               OR corpus_per IS NULL"""
        ),
        (
            "Holdings linked to unknown funds",
            """SELECT COUNT(*) FROM fund_holdings h
               LEFT JOIN fund_master f ON h.scheme_code = f.scheme_code
               WHERE f.scheme_code IS NULL"""
        ),
        (
            "Holdings linked to unknown securities",
            """SELECT COUNT(*) FROM fund_holdings h
               LEFT JOIN security_master s ON h.security_key = s.security_key
               WHERE s.security_key IS NULL"""
        ),
    ]

    for label, query in checks:
        count = conn.execute(query).fetchone()[0]
        if count:
            errors.append(f"{label}: {count:,}")
        else:
            print(f"PASS: {label}")

    # Foreign-key integrity
    foreign_key_errors = conn.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()

    if foreign_key_errors:
        errors.append(
            f"Foreign-key violations: {len(foreign_key_errors)}"
        )
    else:
        print("PASS: Foreign-key integrity")

    latest_date = conn.execute(
        "SELECT MAX(portfolio_date) FROM fund_holdings"
    ).fetchone()[0]

    print(f"Latest portfolio date: {latest_date}")

    conn.close()

    if errors:
        print("\nDATABASE VALIDATION FAILED")
        for error in errors:
            print("FAIL:", error)
        sys.exit(1)

    print("\nDATABASE VALIDATION PASSED")

if __name__ == "__main__":
    main()
