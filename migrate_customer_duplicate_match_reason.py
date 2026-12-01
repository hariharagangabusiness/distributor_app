"""Adds CustomerDuplicateReviews.MatchReason (location_name / phone / phone+location_name).
Existing rows were all location+name matches. Idempotent.

Usage: python migrate_customer_duplicate_match_reason.py
"""
import sqlite3
from db import DB_PATH


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        if "MatchReason" in [r[1] for r in conn.execute("PRAGMA table_info(CustomerDuplicateReviews)")]:
            print("CustomerDuplicateReviews.MatchReason already exists - skipping.")
            return
        conn.execute("ALTER TABLE CustomerDuplicateReviews ADD COLUMN MatchReason TEXT")
        conn.execute("UPDATE CustomerDuplicateReviews SET MatchReason='location_name'")
        conn.commit()
        print("Added CustomerDuplicateReviews.MatchReason.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
