"""One-time migration: customer-level ARC (Annual Rate Contract) pricing and volume incentives.

Adds the activation/config columns on Customers; the CustomerArcRates, CustomerIncentiveSlabs and
CustomerIncentivePayouts tables come from db/schema.sql via db.init_db(). Everything defaults to
OFF, so nothing changes until an Admin activates it on a customer. Safe to re-run.

Usage: python migrate_customer_arc_and_incentives.py
"""
import db

COLUMNS = (
    ("ArcActive", "INTEGER DEFAULT 0"),
    ("VolumeIncentiveActive", "INTEGER DEFAULT 0"),
    ("IncentivePeriodType", "TEXT DEFAULT 'Monthly'"),
    ("IncentiveMetricType", "TEXT DEFAULT 'Turnover'"),
    ("IncentiveIncludeBranches", "INTEGER DEFAULT 0"),
)


def column_exists(conn, table, column):
    return column in [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def main():
    db.init_db()  # creates the three new tables and their indexes if missing
    conn = db.get_conn()
    try:
        for name, ddl in COLUMNS:
            if not column_exists(conn, "Customers", name):
                conn.execute(f"ALTER TABLE Customers ADD COLUMN {name} {ddl}")
                print(f"Added Customers.{name}.")
            else:
                print(f"Customers.{name} already exists - skipping.")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
