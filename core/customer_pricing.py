"""Customer-level ARC contract rates and volume incentives (configured by an Admin on the Customer page)."""
import calendar
import db
from datetime import date, datetime

PERIOD_TYPES = ("Monthly", "Quarterly", "Annual")
METRIC_TYPES = ("Turnover", "Quantity")
REWARD_TYPES = ("PercentRebate", "PerUnitAmount", "FlatBonus")
ROW_STATUSES = ("Active", "Inactive")
PAYOUT_NEXT_STATUS = {"Pending": "Approved", "Approved": "Settled"}


def now_stamp():
    return datetime.now().isoformat(timespec="seconds")


def get_arc_rate(customer_id, product_id, sale_date, qty):
    """Contract rate in force for this customer/product on sale_date at this quantity, else None.
    With several matching rows the highest MinQty tier wins, then the newest."""
    row = db.query("""SELECT r.ContractRate FROM CustomerArcRates r JOIN Customers c ON c.CustomerID=r.CustomerID
                    WHERE c.ArcActive=1 AND r.CustomerID=? AND r.ProductID=? AND r.Status='Active'
                      AND COALESCE(r.ValidFrom,'') <= ? AND (COALESCE(r.ValidTo,'')='' OR r.ValidTo >= ?)
                      AND COALESCE(r.MinQty,0) <= ?
                    ORDER BY r.MinQty DESC, r.ValidFrom DESC, r.Id DESC LIMIT 1""",
                   (customer_id, product_id, sale_date, sale_date, round(qty, 4)), one=True)
    return row["ContractRate"] if row else None


def lock_arc_prices(customer_id, sale_date, lines, user):
    """For a non-Admin, replaces each line's unit price with the ARC rate where one applies.
    `lines` are (product_id, qty, unit_price[, discount]) tuples. Returns (lines, changed_count)."""
    if user and user["Role"] == "Admin":
        return lines, 0
    # MinQty is judged on the product's total in the sale, so splitting a line can't dodge the lock.
    totals = {}
    for line in lines:
        totals[line[0]] = totals.get(line[0], 0) + line[1]
    out, changed = [], 0
    for line in lines:
        rate = get_arc_rate(customer_id, line[0], sale_date, totals[line[0]])
        if rate is not None:
            changed += abs(line[2] - rate) > 0.005
            line = (line[0], line[1], rate) + tuple(line[3:])
        out.append(line)
    return out, changed


def period_bounds(period_type, on_date):
    """(start, end, label) of the period containing on_date. Quarters/years follow April-March."""
    y, m = on_date.year, on_date.month
    fy = y if m >= 4 else y - 1
    fy_label = f"FY{fy}-{(fy + 1) % 100:02d}"
    if period_type == "Annual":
        return date(fy, 4, 1), date(fy + 1, 3, 31), fy_label
    if period_type == "Quarterly":
        first = (m - 1) // 3 * 3 + 1
        end = date(y, first + 2, calendar.monthrange(y, first + 2)[1])
        return date(y, first, 1), end, f"{fy_label} Q{(m - 4) % 12 // 3 + 1}"
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1]), f"{y}-{m:02d}"


def incentive_progress(customer, customer_ids, on_date):
    """Volume, qualified slab, accrued incentive and gap to the next slab for the period containing
    on_date, or None when the customer's volume incentive isn't active. `customer_ids` are the
    accounts whose sales count."""
    if not customer["VolumeIncentiveActive"]:
        return None
    start, end, label = period_bounds(customer["IncentivePeriodType"], on_date)
    marks = ",".join("?" * len(customer_ids))
    where = f"s.CustomerID IN ({marks}) AND s.Status NOT IN ('Draft','Cancelled') AND s.SaleDate BETWEEN ? AND ?"
    params = tuple(customer_ids) + (start.isoformat(), end.isoformat())
    turnover = round(db.query(f"SELECT COALESCE(SUM(s.TaxableAmount),0) v FROM Sales s WHERE {where}",
                              params, one=True)["v"], 2)
    qty = round(db.query(f"""SELECT COALESCE(SUM(sl.Qty),0) v FROM SalesLines sl
                           JOIN Sales s ON s.SaleID=sl.SaleID WHERE {where}""", params, one=True)["v"], 2)
    metric = customer["IncentiveMetricType"]
    achieved = qty if metric == "Quantity" else turnover
    slabs = db.query("""SELECT * FROM CustomerIncentiveSlabs WHERE CustomerID=? AND Status='Active'
                      ORDER BY MinThreshold, Id""", (customer["CustomerID"],))
    met = [s for s in slabs if s["MinThreshold"] <= achieved
           and (s["MaxThreshold"] is None or achieved <= s["MaxThreshold"])]
    slab = met[-1] if met else None
    earned = 0.0
    if slab:
        kind, value = slab["RewardType"], slab["RewardValue"]
        if kind == "PercentRebate":
            earned = turnover * value / 100
        elif kind == "PerUnitAmount":
            earned = qty * value
        else:
            earned = value
    next_slab = next((s for s in slabs if s["MinThreshold"] > achieved), None)
    return {"label": label, "start": start.isoformat(), "end": end.isoformat(), "metric": metric,
            "achieved": achieved, "turnover": turnover, "qty": qty, "slab": slab, "earned": round(earned, 2),
            "next_slab": next_slab, "gap": round(next_slab["MinThreshold"] - achieved, 2) if next_slab else None}


def generate_payout(customer, customer_ids, on_date, today, notes, username):
    """Stores a Pending payout for the finished period containing on_date, replacing any Pending one
    it overlaps. Raises ValueError if that would pay a period twice. Returns the progress dict."""
    with db.transaction():
        p = incentive_progress(customer, customer_ids, on_date)
        if p is None:
            raise ValueError("Volume incentive isn't active for this customer.")
        if p["end"] >= today:
            raise ValueError(f"Period {p['label']} hasn't ended yet - generate its payout after {p['end']}.")
        overlap = "CustomerID=? AND PeriodStart<=? AND PeriodEnd>=?"
        args = (customer["CustomerID"], p["end"], p["start"])
        if db.query(f"SELECT 1 FROM CustomerIncentivePayouts WHERE {overlap} AND Status<>'Pending'", args, one=True):
            raise ValueError(f"An approved or settled payout already covers {p['label']}.")
        db.execute(f"DELETE FROM CustomerIncentivePayouts WHERE {overlap} AND Status='Pending'", args)
        db.execute("""INSERT INTO CustomerIncentivePayouts (CustomerID, PeriodLabel, PeriodStart, PeriodEnd,
                    AchievedVolume, SlabID, EarnedAmount, Status, Notes, CreatedBy, CreatedAt)
                    VALUES (?,?,?,?,?,?,?,'Pending',?,?,?)""",
                   (customer["CustomerID"], p["label"], p["start"], p["end"], p["achieved"],
                    p["slab"]["Id"] if p["slab"] else None, p["earned"], notes, username, now_stamp()))
        return p


def retire_pricing(customer_id):
    """Before a customer is merged away: its rates/slabs are switched off, so moving them to the
    survivor never changes the survivor's pricing without an Admin re-activating a row."""
    db.execute("UPDATE CustomerArcRates SET Status='Inactive' WHERE CustomerID=?", (customer_id,))
    db.execute("UPDATE CustomerIncentiveSlabs SET Status='Inactive' WHERE CustomerID=?", (customer_id,))
