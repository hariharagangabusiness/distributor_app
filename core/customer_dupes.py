"""Duplicate-customer detection (nearby GPS + partial name match) and safe merge.

A sale saved with GPS coordinates stamps those coordinates on its Customer. Every other
active customer with stored coordinates within CompanySettings.CustomerDuplicateRadiusMeters
(default 1.0 m) AND sharing part of the name is queued as a pending CustomerDuplicateReviews
row for an Admin to merge or dismiss.
"""
import math
import re

import db

DEFAULT_RADIUS_METERS = 1.0
_EMPTY_BACKFILL_FIELDS = ("ContactPerson", "Phone", "Email", "Address", "Latitude", "Longitude",
                          "Zone", "GSTIN", "State", "StateCode")


def haversine_meters(lat1, lng1, lat2, lng2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def parse_radius(raw, default=DEFAULT_RADIUS_METERS):
    """Positive number (decimals allowed) or the default."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return default
    return v if v > 0 and math.isfinite(v) else default


def get_radius_meters():
    row = db.query("SELECT CustomerDuplicateRadiusMeters AS r FROM CompanySettings WHERE SettingsID=1", one=True)
    return parse_radius(row["r"] if row else None)


def _tokens(name):
    return {t for t in re.split(r"\W+", (name or "").lower()) if len(t) >= 2}


def names_partially_match(a, b):
    """Case-insensitive substring either way, or any shared word token."""
    a_n, b_n = " ".join((a or "").lower().split()), " ".join((b or "").lower().split())
    if not a_n or not b_n:
        return False
    if a_n in b_n or b_n in a_n:
        return True
    return bool(_tokens(a) & _tokens(b))


def _shared_term(a, b):
    shared = sorted(_tokens(a) & _tokens(b))
    if shared:
        return shared[0]
    a_n, b_n = " ".join((a or "").lower().split()), " ".join((b or "").lower().split())
    return a_n if a_n in b_n else b_n


def capture_customer_location(customer_id, sale_id, lat_raw, lng_raw):
    """Stores the sale's coordinates on the customer, then queues duplicate reviews.
    Returns the list of new/existing pending ReviewIDs it flagged. Never raises on bad input."""
    try:
        lat, lng = float(lat_raw), float(lng_raw)
    except (TypeError, ValueError):
        return []
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        return []
    me = db.query("SELECT CustomerID, CustomerName, IsUnassignedBucket FROM Customers WHERE CustomerID=?",
                  (customer_id,), one=True)
    if not me or me["IsUnassignedBucket"]:
        return []
    db.execute("UPDATE Customers SET Latitude=?, Longitude=? WHERE CustomerID=?", (lat, lng, customer_id))

    radius = get_radius_meters()
    review_ids = []
    others = db.query("""SELECT CustomerID, CustomerName, Latitude, Longitude FROM Customers
                       WHERE Active=1 AND IsUnassignedBucket=0 AND CustomerID<>?
                         AND Latitude IS NOT NULL AND Longitude IS NOT NULL""", (customer_id,))
    for o in others:
        dist = haversine_meters(lat, lng, o["Latitude"], o["Longitude"])
        if dist > radius or not names_partially_match(me["CustomerName"], o["CustomerName"]):
            continue
        term = _shared_term(me["CustomerName"], o["CustomerName"])
        existing = db.query("""SELECT ReviewID FROM CustomerDuplicateReviews WHERE Status='pending' AND
                             ((CustomerID=? AND MatchedCustomerID=?) OR (CustomerID=? AND MatchedCustomerID=?))""",
                            (customer_id, o["CustomerID"], o["CustomerID"], customer_id), one=True)
        if existing:
            db.execute("UPDATE CustomerDuplicateReviews SET DistanceMeters=?, MatchedTerm=?, SaleID=? WHERE ReviewID=?",
                       (dist, term, sale_id, existing["ReviewID"]))
            review_ids.append(existing["ReviewID"])
        else:
            review_ids.append(db.execute(
                """INSERT INTO CustomerDuplicateReviews (CustomerID, MatchedCustomerID, SaleID, DistanceMeters, MatchedTerm)
                   VALUES (?,?,?,?,?)""", (customer_id, o["CustomerID"], sale_id, dist, term)))
    return review_ids


def customer_stats(customer_id):
    row = db.query("""SELECT COUNT(*) AS n, COALESCE(SUM(TotalAmount),0) AS total FROM Sales
                    WHERE CustomerID=? AND Status<>'Cancelled'""", (customer_id,), one=True)
    due = db.query("""SELECT COALESCE(SUM(TaxableAmount - AmountReceived),0) AS due FROM Sales
                    WHERE CustomerID=? AND Status='Completed'""", (customer_id,), one=True)["due"]
    return {"sale_count": row["n"], "total_sales": round(row["total"], 2), "balance_due": round(max(due, 0), 2)}


def merge_customers(survivor_id, duplicate_id, review_id=None):
    """Re-points every CustomerID reference from duplicate to survivor, backfills the survivor's
    empty fields, deactivates the duplicate and closes matching reviews. Atomic."""
    if survivor_id == duplicate_id:
        raise ValueError("Survivor and duplicate must differ.")
    with db.transaction():
        surv = db.query("SELECT * FROM Customers WHERE CustomerID=?", (survivor_id,), one=True)
        dup = db.query("SELECT * FROM Customers WHERE CustomerID=?", (duplicate_id,), one=True)
        if not surv or not dup:
            raise ValueError("Customer not found.")
        tables = [r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            if t in ("Customers", "CustomerDuplicateReviews"):
                continue
            if "CustomerID" in [c["name"] for c in db.query(f"PRAGMA table_info({t})")]:
                db.execute(f"UPDATE {t} SET CustomerID=? WHERE CustomerID=?", (survivor_id, duplicate_id))
        # Keep the 2-level parent hierarchy valid: the survivor can't become its own child/parent.
        if surv["ParentCustomerID"] == duplicate_id:
            db.execute("UPDATE Customers SET ParentCustomerID=NULL WHERE CustomerID=?", (survivor_id,))
            surv = db.query("SELECT * FROM Customers WHERE CustomerID=?", (survivor_id,), one=True)
        db.execute("UPDATE Customers SET ParentCustomerID=? WHERE ParentCustomerID=?", (survivor_id, duplicate_id))
        for field in _EMPTY_BACKFILL_FIELDS:
            if surv[field] in (None, "") and dup[field] not in (None, ""):
                db.execute(f"UPDATE Customers SET {field}=? WHERE CustomerID=?", (dup[field], survivor_id))
        if surv["ParentCustomerID"] is None and dup["ParentCustomerID"] not in (None, survivor_id):
            has_kids = db.query("SELECT 1 FROM Customers WHERE ParentCustomerID=? LIMIT 1", (survivor_id,), one=True)
            if not has_kids:
                db.execute("UPDATE Customers SET ParentCustomerID=? WHERE CustomerID=?",
                           (dup["ParentCustomerID"], survivor_id))
        db.execute("UPDATE Customers SET Active=0, ParentCustomerID=NULL WHERE CustomerID=?", (duplicate_id,))
        db.execute("""UPDATE CustomerDuplicateReviews SET Status='merged' WHERE Status='pending' AND
                    ((CustomerID=? AND MatchedCustomerID=?) OR (CustomerID=? AND MatchedCustomerID=?))""",
                   (survivor_id, duplicate_id, duplicate_id, survivor_id))
        # Any other pending review involving the retired duplicate no longer applies.
        db.execute("""UPDATE CustomerDuplicateReviews SET Status='dismissed' WHERE Status='pending'
                    AND (CustomerID=? OR MatchedCustomerID=?)""", (duplicate_id, duplicate_id))
