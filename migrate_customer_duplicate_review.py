"""One-time migration: customer duplicate detection from sale locations.

- CompanySettings.CustomerDuplicateRadiusMeters (REAL, default 1.0) - Admin-set radius.
- CustomerDuplicateReviews - pending/merged/dismissed duplicate candidates.

Customers.Latitude/Longitude already exist. Nothing existing is changed; safe to re-run.

Usage: python migrate_customer_duplicate_review.py
"""
import sqlite3
from db import DB_PATH


def column_exists(conn, table, column):
    return column in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        if not column_exists(conn, "CompanySettings", "CustomerDuplicateRadiusMeters"):
            conn.execute("ALTER TABLE CompanySettings ADD COLUMN CustomerDuplicateRadiusMeters REAL NOT NULL DEFAULT 1.0")
            print("Added CompanySettings.CustomerDuplicateRadiusMeters.")
        else:
            print("CompanySettings.CustomerDuplicateRadiusMeters already exists - skipping.")
        if not table_exists(conn, "CustomerDuplicateReviews"):
            conn.execute("""
                CREATE TABLE CustomerDuplicateReviews (
                    ReviewID            INTEGER PRIMARY KEY AUTOINCREMENT,
                    CustomerID          INTEGER NOT NULL,
                    MatchedCustomerID   INTEGER NOT NULL,
                    SaleID              INTEGER,
                    DistanceMeters      REAL,
                    MatchedTerm         TEXT,
                    Status              TEXT NOT NULL DEFAULT 'pending',
                    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
                    FOREIGN KEY (MatchedCustomerID) REFERENCES Customers(CustomerID)
                )""")
            print("Created CustomerDuplicateReviews table.")
        else:
            print("CustomerDuplicateReviews already exists - skipping.")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_custdupreview_status ON CustomerDuplicateReviews(Status)")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
