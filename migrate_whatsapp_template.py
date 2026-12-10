"""One-time migration: adds CompanySettings.WhatsAppMessageTemplate (NULL = built-in message).

Usage: python migrate_whatsapp_template.py
"""
import sqlite3
from db import DB_PATH


def main():
    conn = sqlite3.connect(DB_PATH)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(CompanySettings)")]
        if "WhatsAppMessageTemplate" not in cols:
            conn.execute("ALTER TABLE CompanySettings ADD COLUMN WhatsAppMessageTemplate TEXT")
            conn.commit()
            print("Added CompanySettings.WhatsAppMessageTemplate.")
        else:
            print("CompanySettings.WhatsAppMessageTemplate already exists - nothing to do.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
