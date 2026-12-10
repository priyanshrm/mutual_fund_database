
import requests
import pandas as pd
import time
from pathlib import Path

# --------------------------------------------------
# PATHS
# --------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent.parent
EXPORT_DIR = PROJECT_DIR / "exports"
EXPORT_DIR.mkdir(exist_ok=True)

OUTPUT_FILE = EXPORT_DIR / "groww_mutual_fund_universe.csv"
TEMP_FILE = EXPORT_DIR / "groww_mutual_fund_universe.tmp.csv"

BASE_URL = "https://groww.in/v1/api/search/v3/query/filter_derived_data/st_filter"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "x-app-id": "growwWeb",
    "x-device-type": "desktop",
    "x-platform": "web"
}

PARAMS = {
    "available_for_investment": "true",
    "doc_type": "scheme",
    "index": "false",
    "plan_type": "Direct",
    "scheme_type": "Growth",
    "page": 0,
    "size": 100,
    "sort_by": 3
}


def fetch_funds():

    all_funds = []
    page = 0

    while True:

        params = PARAMS.copy()
        params["page"] = page

        response = requests.get(
            BASE_URL,
            headers=HEADERS,
            params=params,
            timeout=30
        )

        response.raise_for_status()
        data = response.json()

        funds = data.get("content", [])

        if not funds:
            break

        all_funds.extend(funds)

        print(f"Page {page}: {len(funds)} funds collected")

        page += 1
        time.sleep(0.5)

    return all_funds


def main():

    print("Starting Groww fund discovery...")

    funds = fetch_funds()

    if not funds:
        raise RuntimeError(
            "Fund discovery returned zero funds. "
            "Existing universe file has been preserved."
        )

    df = pd.DataFrame(funds)

    if "scheme_code" not in df.columns:
        raise RuntimeError("scheme_code column missing from API response.")

    df["scheme_code"] = df["scheme_code"].astype("string").str.strip()

    if df["scheme_code"].isna().any() or (df["scheme_code"] == "").any():
        raise RuntimeError("Missing or empty scheme_code values detected.")

    df = df.drop_duplicates(subset=["scheme_code"])

    if len(df) < 1000:
        raise RuntimeError(
            f"Unexpectedly small fund universe: {len(df)}. "
            "Existing universe file has been preserved."
        )

    df.to_csv(TEMP_FILE, index=False)

    # Replace existing universe only after successful validation.
    TEMP_FILE.replace(OUTPUT_FILE)

    print("\nDiscovery completed.")
    print(f"Total unique schemes: {len(df)}")
    print(f"Saved to: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
