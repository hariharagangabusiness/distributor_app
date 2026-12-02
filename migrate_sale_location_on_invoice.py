"""One-time migration: Sales.Latitude / Sales.Longitude - the GPS fix captured when a sale was
saved, shown with a Google Maps link on the invoice. Existing sales stay NULL (no location was
stored on them; LocationLogs rows are not back-filled). Safe to re-run.

Usage: python migrate_sale_location_on_invoice.py
"""
import sqlite3
from db import DB_PATH


def column_exists(conn, table, column):
    return column in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        for col in ("Latitude", "Longitude"):
            if not column_exists(conn, "Sales", col):
                conn.execute(f"ALTER TABLE Sales ADD COLUMN {col} REAL")
                print(f"Added Sales.{col}.")
            else:
                print(f"Sales.{col} already exists - skipping.")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
