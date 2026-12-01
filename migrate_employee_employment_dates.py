"""Adds Employees.StartDate and Employees.LastWorkingDate (ISO YYYY-MM-DD, optional). Idempotent.

Usage: python migrate_employee_employment_dates.py
"""
import sqlite3
from db import DB_PATH


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(Employees)")]
        for col in ("StartDate", "LastWorkingDate"):
            if col in cols:
                print(f"Employees.{col} already exists - skipping.")
            else:
                conn.execute(f"ALTER TABLE Employees ADD COLUMN {col} TEXT")
                print(f"Added Employees.{col}.")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
