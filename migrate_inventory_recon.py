"""Adds Inventory Recon: inventory_recon_cycles + inventory_recon_lines (monthly audit-only
sign-off snapshots, immutable once signed off via DB triggers). The DDL lives in db/schema.sql
(CREATE ... IF NOT EXISTS, re-run by db.init_db()), so this just applies it and verifies.
Existing data is untouched; safe to run repeatedly.

No default Access Control rows are seeded - Admin only until an Admin enables 'Inventory Recon'
(view) / 'Inventory Recon Sign-off' for a role under Settings > Access Control.

Usage: python migrate_inventory_recon.py
"""
import db


def main():
    db.init_db()
    conn = db.get_conn()
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE '%recon%'")}
    finally:
        conn.close()
    missing = {"inventory_recon_cycles", "inventory_recon_lines"} - names
    if missing:
        raise RuntimeError(f"Inventory Recon migration failed, missing: {sorted(missing)}")
    print("Inventory Recon tables + immutability triggers are in place.")


if __name__ == "__main__":
    main()
