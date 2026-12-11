import argparse
import csv
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

from config import TIME_ZONE, DATABASE_PATH, LOG_PATH, PROJECT_ROOT
from tenderite.database import Store
from tenderite.downloader import Downloader
from tenderite.dashboard_scraper import fetch_applications

ID_PATTERN = re.compile(r"^[0-9]+$")

def load_csv_applications(csv_path):
    records = []
    with open(csv_path, "r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        required = {"order_id", "due_date"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("CSV must contain columns: order_id,due_date")
        for row in reader:
            order_id = (row.get("order_id") or "").strip()
            due_date = (row.get("due_date") or "").strip()
            if not ID_PATTERN.fullmatch(order_id):
                logging.warning("Skipping invalid Order ID: %r", order_id)
                continue
            datetime.strptime(due_date, "%Y-%m-%d")
            records.append({
                "order_id": order_id,
                "due_date": due_date,
                "application": "",
                "client": ""
            })
    return records

def main():
    parser = argparse.ArgumentParser(description="Tenderite Document Manager")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--live", action="store_true",
                        help="Read applications from the authenticated Tenderite dashboard")
    source.add_argument("--csv", help="Use a CSV containing order_id,due_date")
    parser.add_argument("--date", help="Override today's date (YYYY-MM-DD), for testing")
    parser.add_argument("--show-browser", action="store_true",
                        help="Show Chromium while reading the dashboard")
    args = parser.parse_args()

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_PATH,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s"
    )

    today = args.date or datetime.now(ZoneInfo(TIME_ZONE)).date().isoformat()
    datetime.strptime(today, "%Y-%m-%d")

    if args.live:
        session_path = PROJECT_ROOT / "data" / "tenderite_session.json"
        print("Connecting to Tenderite dashboard...")
        records = fetch_applications(session_path, headless=not args.show_browser)
        source_label = "live dashboard"
    else:
        records = load_csv_applications(args.csv)
        source_label = args.csv

    due_today = [r for r in records if r["due_date"] == today]
    print(f"Source: {source_label}")
    print(f"Local date: {today} ({TIME_ZONE})")
    print(f"Applications extracted: {len(records)}")
    print(f"Applications due today: {len(due_today)}")

    store = Store(DATABASE_PATH)
    downloader = Downloader(store)

    if not due_today:
        print("No applications are due today. Nothing to download.")
        return

    for record in due_today:
        order_id = record["order_id"]
        result = downloader.process_order(order_id, record["due_date"])
        result["application"] = record.get("application", "")
        result["client"] = record.get("client", "")
        print(result)
        logging.info("Order processing result: %s", result)

if __name__ == "__main__":
    main()
