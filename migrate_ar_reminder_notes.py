"""One-time migration: adds ARReminderNotes - timestamped, user-attributed follow-up notes
left against an Accounts Receivable invoice (or whole account). Nothing existing is
changed. Safe to run multiple times.

Usage: python migrate_ar_reminder_notes.py
"""
import sqlite3
from db import DB_PATH


def table_exists(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        if not table_exists(conn, "ARReminderNotes"):
            conn.execute("""
                CREATE TABLE ARReminderNotes (
                    NoteID              INTEGER PRIMARY KEY AUTOINCREMENT,
                    CustomerID          INTEGER NOT NULL,
                    SaleID              INTEGER,
                    Note                TEXT NOT NULL,
                    CreatedByUserID     INTEGER,
                    CreatedByUsername   TEXT,
                    CreatedAt           TEXT NOT NULL DEFAULT (datetime('now')),
                    FOREIGN KEY (CustomerID) REFERENCES Customers(CustomerID),
                    FOREIGN KEY (SaleID) REFERENCES Sales(SaleID)
                )""")
            print("Created ARReminderNotes table.")
        else:
            print("ARReminderNotes already exists - skipping.")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_arremindernotes_customer ON ARReminderNotes(CustomerID)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_arremindernotes_sale ON ARReminderNotes(SaleID)")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
