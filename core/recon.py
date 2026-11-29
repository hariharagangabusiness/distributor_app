"""Inventory Recon maths + cycle lifecycle.

Everything is derived from the InventoryTransactions ledger, which is already the single source
of truth for stock: it only has rows for Completed sales (drafts post nothing; deleting/editing a
sale removes its rows), and a Stock Issue's stock-out/return/free rows are posted once - so
bucketing the ledger by TransactionType cannot double-count direct sales vs stock issues vs
purchases vs adjustments.

    Expected = Opening + Purchases - Sales + Adjustments
    Variance = Physical - Expected          (Physical None = not counted -> no variance)

"Sales" is NET of Return-In, not the raw Issue total: a day's Stock Issue deducts its full
QtyIssued up front, and whatever a salesperson doesn't sell comes back as a same-size Return-In -
counting that gross would show "sold" numbers dominated by stock that merely rode in a van for a
day and came straight back, which isn't useful at a glance (it still nets to the same Expected/
Variance either way). Netting Return-In into Sales here keeps the summary view to genuine
sold-or-given-away stock; the full gross Issue/Return-In detail is still available via the
per-product drill-down, which reads the raw ledger directly.

Valuation uses Products.CostPrice (the app's standard cost) for every column, so the value
columns reconcile exactly like the quantity columns.
"""
import db
from core.helpers import today_str

SALE_TYPES = ("Sale", "Issue", "Free Scheme")  # warehouse stock leaving for customers/salespeople


def _r(x):
    return round(x or 0, 2)


def earliest_txn_date():
    r = db.query("SELECT MIN(TransactionDate) d FROM InventoryTransactions", one=True)
    return r["d"] if r and r["d"] else None


def compute(start, end, opening_override=None, physical=None):
    """Per-product recon rows for [start, end] (inclusive, ISO dates; start None = inception).
    opening_override {pid: qty} replaces the ledger-derived opening (carry-forward of a signed-off
    count). physical {pid: qty} supplies counted stock. 'Opening Stock' ledger rows count as opening
    (not an adjustment) for any product that has no carried-forward opening."""
    opening_override = opening_override or {}
    physical = physical or {}
    agg = {}
    for r in db.query("""SELECT ProductID, TransactionType, (TransactionDate < ?) AS before, SUM(QtyChange) q
                         FROM InventoryTransactions WHERE TransactionDate <= ?
                         GROUP BY ProductID, TransactionType, before""", (start or "", end)):
        a = agg.setdefault(r["ProductID"], dict(opening=0, purchased=0, sold=0, adjusted=0))
        q, t = r["q"] or 0, r["TransactionType"]
        if r["before"] or (t == "Opening Stock" and r["ProductID"] not in opening_override):
            a["opening"] += q
        elif t == "Purchase":
            a["purchased"] += q
        elif t in SALE_TYPES:
            a["sold"] -= q
        elif t == "Return-In":
            a["sold"] -= q  # nets back out the Issue it reverses - see module docstring
        else:  # Adjustment-In/Out, Return-Out, in-period Opening Stock
            a["adjusted"] += q
    rows = []
    for p in db.query("SELECT ProductID, ProductName, SKU, Category, Unit, CostPrice FROM Products ORDER BY ProductName"):
        pid, cost = p["ProductID"], p["CostPrice"] or 0
        a = agg.get(pid, dict(opening=0, purchased=0, sold=0, adjusted=0))
        opening = opening_override.get(pid, a["opening"])
        expected = opening + a["purchased"] - a["sold"] + a["adjusted"]
        phys = physical.get(pid)
        row = dict(ProductID=pid, ProductName=p["ProductName"], SKU=p["SKU"], Category=p["Category"], Unit=p["Unit"],
                   unit_cost=_r(cost), opening_qty=_r(opening), purchased_qty=_r(a["purchased"]),
                   sold_qty=_r(a["sold"]), adjusted_qty=_r(a["adjusted"]), expected_qty=_r(expected),
                   physical_qty=None if phys is None else _r(phys))
        for k in ("opening", "purchased", "sold", "adjusted", "expected"):
            row[k + "_val"] = _r(row[k + "_qty"] * cost)
        row["physical_val"] = None if phys is None else _r(phys * cost)
        row["variance_qty"] = None if phys is None else _r(phys - expected)
        row["variance_val"] = None if phys is None else _r(row["variance_qty"] * cost)
        row["remarks"] = ""
        if any(row[k] for k in ("opening_qty", "purchased_qty", "sold_qty", "adjusted_qty", "expected_qty")) \
                or phys is not None:
            rows.append(row)
    return rows


def totals(rows):
    t = {}
    for k in ("opening", "purchased", "sold", "adjusted", "expected", "physical", "variance"):
        t[k + "_qty"] = _r(sum(r[k + "_qty"] or 0 for r in rows))
        t[k + "_val"] = _r(sum(r[k + "_val"] or 0 for r in rows))
    t["variance_count"] = sum(1 for r in rows if r["variance_qty"] and abs(r["variance_qty"]) > 0.001)
    return t


# ---- cycles -------------------------------------------------------------------------------

def last_signed_off():
    return db.query("SELECT * FROM inventory_recon_cycles WHERE status='signed_off' ORDER BY period_end DESC, id DESC LIMIT 1", one=True)


def get_open_cycle():
    """The one open cycle, created on first use: starts the day after the last sign-off, or at the
    earliest ledger date (business inception) if there has been none."""
    c = db.query("SELECT * FROM inventory_recon_cycles WHERE status='open' ORDER BY id DESC LIMIT 1", one=True)
    if c:
        return c
    last = last_signed_off()
    start = _next_day(last["period_end"]) if last else (earliest_txn_date() or today_str())
    cid = db.execute("INSERT INTO inventory_recon_cycles (period_start) VALUES (?)", (start,))
    return db.query("SELECT * FROM inventory_recon_cycles WHERE id=?", (cid,), one=True)


def _next_day(d):
    from datetime import date, timedelta
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def carried_openings(cycle):
    """{pid: qty} carried from the latest signed-off cycle that ends before `cycle` starts:
    its counted physical qty, else its expected qty."""
    prev = db.query("""SELECT id FROM inventory_recon_cycles WHERE status='signed_off' AND period_end < ?
                       ORDER BY period_end DESC LIMIT 1""", (cycle["period_start"],), one=True)
    if not prev:
        return {}
    return {r["product_id"]: (r["physical_qty"] if r["physical_qty"] is not None else r["expected_qty"])
            for r in db.query("SELECT product_id, physical_qty, expected_qty FROM inventory_recon_lines WHERE cycle_id=?", (prev["id"],))}


def saved_inputs(cycle_id):
    rows = db.query("SELECT product_id, physical_qty, remarks FROM inventory_recon_lines WHERE cycle_id=?", (cycle_id,))
    return ({r["product_id"]: r["physical_qty"] for r in rows if r["physical_qty"] is not None},
            {r["product_id"]: r["remarks"] or "" for r in rows})


def open_cycle_rows(cycle, as_of):
    phys, remarks = saved_inputs(cycle["id"])
    rows = compute(cycle["period_start"], as_of, carried_openings(cycle), phys)
    for r in rows:
        r["remarks"] = remarks.get(r["ProductID"], "")
    return rows


def signed_cycle_rows(cycle_id):
    return [dict(r) for r in db.query("""SELECT l.*, l.product_id AS ProductID, p.ProductName, p.SKU, p.Category, p.Unit
                                          FROM inventory_recon_lines l JOIN Products p ON p.ProductID = l.product_id
                                          WHERE l.cycle_id=? ORDER BY p.ProductName""", (cycle_id,))]


def itd_rows(as_of):
    """Cumulative inception -> as_of. Physical = latest carried count rolled forward by ledger
    movement since (or the open cycle's entered count) - so variance = unresolved count differences,
    which drops to 0 once staff post the adjustment (dated on/before the closed period end)."""
    rows = compute(None, as_of)
    cycle = get_open_cycle()
    if as_of >= cycle["period_start"]:
        cur = {r["ProductID"]: r for r in open_cycle_rows(cycle, as_of)}
        counted = {pid: (r["physical_qty"] if r["physical_qty"] is not None else r["expected_qty"]) for pid, r in cur.items()}
    else:
        counted = {}
    for r in rows:
        phys = counted.get(r["ProductID"], r["expected_qty"])
        cost = r["unit_cost"]
        r["physical_qty"], r["physical_val"] = _r(phys), _r(phys * cost)
        r["variance_qty"] = _r(phys - r["expected_qty"])
        r["variance_val"] = _r(r["variance_qty"] * cost)
    return rows


def save_counts(cycle_id, qtys, remarks):
    """qtys/remarks {pid: value}; qty None/'' clears the count. Only for an open cycle."""
    with db.transaction():
        c = db.query("SELECT status FROM inventory_recon_cycles WHERE id=?", (cycle_id,), one=True)
        if not c or c["status"] != "open":
            raise ValueError("Only an open cycle can be edited.")
        for pid in set(qtys) | set(remarks):
            q, rem = qtys.get(pid), (remarks.get(pid) or "").strip()
            if db.query("SELECT 1 FROM inventory_recon_lines WHERE cycle_id=? AND product_id=?", (cycle_id, pid), one=True):
                db.execute("UPDATE inventory_recon_lines SET physical_qty=?, remarks=? WHERE cycle_id=? AND product_id=?",
                           (q, rem, cycle_id, pid))
            elif q is not None or rem:
                db.execute("INSERT INTO inventory_recon_lines (cycle_id, product_id, physical_qty, remarks) VALUES (?,?,?,?)",
                           (cycle_id, pid, q, rem))


def sign_off(cycle_id, period_end, user_id, notes=""):
    """Snapshot the open cycle up to period_end, lock it, open the next one. Does NOT touch the ledger."""
    from datetime import date
    try:
        date.fromisoformat(period_end or "")
    except ValueError:
        raise ValueError("Enter a valid period end date.")
    with db.transaction():
        c = db.query("SELECT * FROM inventory_recon_cycles WHERE id=?", (cycle_id,), one=True)
        if not c or c["status"] != "open":
            raise ValueError("This cycle is not open.")
        if period_end < c["period_start"]:
            raise ValueError("Period end cannot be before the cycle start.")
        if period_end > today_str():
            raise ValueError("Period end cannot be in the future.")
        if db.query("SELECT 1 FROM inventory_recon_cycles WHERE status='signed_off' AND period_end >= ?",
                    (c["period_start"],), one=True):
            raise ValueError("Overlaps an already signed-off cycle.")
        rows = open_cycle_rows(c, period_end)
        # Replace the working rows (counts/remarks, already folded into `rows`) with the full snapshot.
        db.execute("DELETE FROM inventory_recon_lines WHERE cycle_id=?", (cycle_id,))
        for r in rows:
            db.execute("""INSERT INTO inventory_recon_lines (cycle_id, product_id, unit_cost, opening_qty, opening_val,
                       purchased_qty, purchased_val, sold_qty, sold_val, adjusted_qty, adjusted_val, expected_qty, expected_val,
                       physical_qty, physical_val, variance_qty, variance_val, remarks)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (cycle_id, r["ProductID"], r["unit_cost"], r["opening_qty"], r["opening_val"], r["purchased_qty"],
                        r["purchased_val"], r["sold_qty"], r["sold_val"], r["adjusted_qty"], r["adjusted_val"],
                        r["expected_qty"], r["expected_val"], r["physical_qty"], r["physical_val"], r["variance_qty"],
                        r["variance_val"], r["remarks"]))
        db.execute("""UPDATE inventory_recon_cycles SET status='signed_off', period_end=?, signed_off_by=?,
                      signed_off_at=datetime('now'), notes=? WHERE id=?""", (period_end, user_id, (notes or "").strip(), cycle_id))
        db.execute("INSERT INTO inventory_recon_cycles (period_start) VALUES (?)", (_next_day(period_end),))
