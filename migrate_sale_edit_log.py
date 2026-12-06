"""Adds the SaleEditLog table (who edited a Sale, why, and the before/after diff) to an existing installation. Safe to re-run."""
import sqlite3
from db import DB_PATH


def table_exists(conn, name):
    return conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        if table_exists(conn, "SaleEditLog"):
            print("SaleEditLog already exists - nothing to do.")
            return
        conn.execute("""
            CREATE TABLE IF NOT EXISTS SaleEditLog (
                LogID INTEGER PRIMARY KEY AUTOINCREMENT, SaleID INTEGER NOT NULL, EditedByUserID INTEGER,
                EditedByUsername TEXT, EditedAt TEXT NOT NULL, EditReason TEXT NOT NULL,
                IsReconciledOverride INTEGER NOT NULL DEFAULT 0, StockIssueID INTEGER,
                ChangesJSON TEXT NOT NULL DEFAULT '{}')
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_saleeditlog_sale ON SaleEditLog(SaleID, EditedAt)")
        conn.commit()
        print("Created SaleEditLog table.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
