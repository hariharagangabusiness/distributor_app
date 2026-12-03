"""One-time migration: Sales.SignedBillPath / Sales.SignedBillUploadedAt - the photo of the
customer-signed paper bill attached to a sale. Existing sales stay NULL. Safe to re-run.

Usage: python migrate_sale_signed_bill.py
"""
import sqlite3
from db import DB_PATH


def column_exists(conn, table, column):
    return column in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        for col in ("SignedBillPath", "SignedBillUploadedAt"):
            if not column_exists(conn, "Sales", col):
                conn.execute(f"ALTER TABLE Sales ADD COLUMN {col} TEXT")
                print(f"Added Sales.{col}.")
            else:
                print(f"Sales.{col} already exists - skipping.")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
