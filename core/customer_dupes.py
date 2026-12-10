"""Duplicate-customer detection (nearby GPS + partial name match, or same phone) and safe merge.

A sale saved with GPS coordinates stamps those coordinates on its Customer. Every other
active customer with stored coordinates within CompanySettings.CustomerDuplicateRadiusMeters
(default 1.0 m) AND sharing part of the name is queued as a pending CustomerDuplicateReviews
row for an Admin to merge or dismiss.
"""
import math
import re

import db
from core.helpers import due_amount_sql
from core.customer_pricing import retire_pricing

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


def normalize_phone(raw):
    """Core 10-digit number (spaces/dashes/+91/leading 0 stripped), or None if blank/invalid."""
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d if len(d) == 10 else None


def capture_customer_location(customer_id, sale_id, lat_raw, lng_raw):
    """Queues duplicate reviews for a customer: (a) stored GPS within the radius AND a partially
    matching name, or (b) the same normalized phone number (works without GPS). A valid sale
    location is first stamped on the customer. Returns the flagged pending ReviewIDs; never raises
    on bad input."""
    me = db.query("SELECT CustomerID, CustomerName, Phone, Latitude, Longitude, IsUnassignedBucket FROM Customers "
                  "WHERE CustomerID=?", (customer_id,), one=True)
    if not me or me["IsUnassignedBucket"]:
        return []
    lat, lng = me["Latitude"], me["Longitude"]
    try:
        new_lat, new_lng = float(lat_raw), float(lng_raw)
        if -90 <= new_lat <= 90 and -180 <= new_lng <= 180 and not (new_lat == 0 and new_lng == 0):
            lat, lng = new_lat, new_lng
            db.execute("UPDATE Customers SET Latitude=?, Longitude=? WHERE CustomerID=?", (lat, lng, customer_id))
    except (TypeError, ValueError):
        pass

    radius = get_radius_meters()
    my_phone = normalize_phone(me["Phone"])
    review_ids = []
    others = db.query("""SELECT CustomerID, CustomerName, Phone, Latitude, Longitude FROM Customers
                       WHERE Active=1 AND IsUnassignedBucket=0 AND CustomerID<>?""", (customer_id,))
    for o in others:
        dist, term, reasons = None, None, []
        if lat is not None and lng is not None and o["Latitude"] is not None and o["Longitude"] is not None:
            d = haversine_meters(lat, lng, o["Latitude"], o["Longitude"])
            if d <= radius and names_partially_match(me["CustomerName"], o["CustomerName"]):
                dist, term = d, _shared_term(me["CustomerName"], o["CustomerName"])
                reasons.append("location_name")
        if my_phone and my_phone == normalize_phone(o["Phone"]):
            reasons.insert(0, "phone")
            term = term or my_phone
        if not reasons:
            continue
        reason = "+".join(reasons)
        existing = db.query("""SELECT ReviewID FROM CustomerDuplicateReviews WHERE Status='pending' AND
                             ((CustomerID=? AND MatchedCustomerID=?) OR (CustomerID=? AND MatchedCustomerID=?))""",
                            (customer_id, o["CustomerID"], o["CustomerID"], customer_id), one=True)
        if existing:
            db.execute("""UPDATE CustomerDuplicateReviews SET DistanceMeters=?, MatchedTerm=?, MatchReason=?,
                       SaleID=COALESCE(?, SaleID) WHERE ReviewID=?""", (dist, term, reason, sale_id, existing["ReviewID"]))
            review_ids.append(existing["ReviewID"])
        else:
            review_ids.append(db.execute(
                """INSERT INTO CustomerDuplicateReviews (CustomerID, MatchedCustomerID, SaleID, DistanceMeters,
                   MatchedTerm, MatchReason) VALUES (?,?,?,?,?,?)""",
                (customer_id, o["CustomerID"], sale_id, dist, term, reason)))
    return review_ids


def customer_stats(customer_id):
    row = db.query("""SELECT COUNT(*) AS n, COALESCE(SUM(TotalAmount),0) AS total FROM Sales
                    WHERE CustomerID=? AND Status<>'Cancelled'""", (customer_id,), one=True)
    due = db.query(f"""SELECT COALESCE(SUM({due_amount_sql()} - AmountReceived),0) AS due FROM Sales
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
        retire_pricing(duplicate_id)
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
