import csv
import os
import re
import statistics
from datetime import datetime, timedelta
from collections import defaultdict
from itertools import combinations

DATASET = "dataset"
SAFETY_BUFFER_RATIO = 0.15


def load_csv(name):
    path = os.path.join(DATASET, name)
    with open(path, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def load_all():
    return {
        "profiles": load_csv("financial_profiles.csv"),
        "events": load_csv("financial_events.csv"),
        "requests": load_csv("requests.csv"),
        "samples": load_csv("sample_requests.csv"),
        "options": load_csv("request_payment_options.csv"),
        "rates": load_csv("exchange_rates.csv"),
        "messages": load_csv("messages.csv"),
        "images": load_csv("images.csv"),
    }


def parse_date(s):
    if not s or s.strip() == "":
        return None
    return datetime.strptime(s.strip(), "%Y-%m-%d").date()


def to_float(s):
    if s is None or s == "" or str(s).strip() == "":
        return None
    return float(s)


def fmt_amount(x):
    if x is None:
        return "0"
    if abs(x - round(x)) < 0.005:
        return str(int(round(x)))
    return f"{x:.2f}"


def group_events_by_user(events):
    by_user = defaultdict(list)
    for e in events:
        by_user[e["user_id"]].append(e)
    return by_user


def group_options_by_request(options):
    by_req = defaultdict(list)
    for o in options:
        by_req[o["request_id"]].append(o)
    for rid in by_req:
        by_req[rid].sort(key=lambda o: o["payment_option_id"])
    return by_req


def profile_by_user(profiles):
    return {p["user_id"]: p for p in profiles}


def balance_at_date(profile, events, target_date):
    balance = float(profile["current_available_balance"])
    for e in events:
        if e["status"] != "settled":
            continue
        d = parse_date(e["settlement_date"]) or parse_date(e["event_date"])
        if d is None or d <= target_date:
            continue
        amt = to_float(e["amount"])
        if amt is None:
            continue
        if e["direction"] == "credit":
            balance -= amt
        elif e["direction"] == "debit":
            balance += amt
    return balance


def normalize_amount(a):
    if a is None:
        return None
    return round(float(a))


STOP_WORDS = ("final", "last", "terminated", "stopped", "ending", "ends")

SALARY_KEYWORDS = (
    "gaji pokok", "gaji bulanan", "gaji baru", "monthly pay",
    "base salary", "salary is", "salary will be", "salary of",
)


def apply_message_salary_override(recurring, messages, user_id):
    user_msgs = [m for m in messages if m.get("user_id") == user_id]
    user_msgs.sort(key=lambda m: m.get("sent_at") or "", reverse=True)
    for m in user_msgs:
        txt = (m.get("message_text") or "").lower()
        if not any(kw in txt for kw in SALARY_KEYWORDS):
            continue
        match = re.search(r'\b(idr|eur|usd|zar|inr)\s+([\d]+(?:[.,]\d+)?)', txt)
        if not match:
            continue
        try:
            amount = float(match.group(2).replace(",", "."))
        except ValueError:
            continue
        if amount <= 0:
            continue
        for r in recurring:
            if r["direction"] == "credit" and r["category"] == "salary":
                r["amount"] = amount
        return recurring
    return recurring


def detect_recurring(events):
    groups = defaultdict(list)
    settled_events = []
    for e in events:
        if e["status"] != "settled":
            continue
        settled_events.append(e)
        amt = to_float(e["amount"])
        if amt is None:
            continue
        key = (e["category"], e["direction"], normalize_amount(amt))
        groups[key].append(e)

    recurring = []
    covered_pairs = set()
    for (cat, direction, _), group in groups.items():
        if len(group) < 3:
            continue
        group.sort(key=lambda e: e["event_date"])
        dates = [parse_date(e["event_date"]) for e in group]
        if any(d is None for d in dates):
            continue
        diffs = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
        monthly_diffs = [d for d in diffs if 25 <= d <= 35]
        if len(monthly_diffs) < len(diffs) * 0.7:
            continue
        latest = group[-1]
        day = parse_date(latest["event_date"]).day
        desc = (latest.get("description") or "").lower()
        if direction == "credit" and any(w in desc for w in STOP_WORDS):
            continue
        covered_pairs.add((cat, direction))
        recurring.append({
            "category": cat, "direction": direction,
            "amount": to_float(latest["amount"]),
            "day_of_month": day,
            "flexibility": latest["flexibility"],
            "minimum_allowed_amount": to_float(latest["minimum_allowed_amount"]),
            "event_id": latest["event_id"],
            "occurrences": len(group),
        })

    dated_settled = []
    for e in settled_events:
        d = parse_date(e["event_date"])
        amt = to_float(e["amount"])
        if d is None or amt is None:
            continue
        dated_settled.append((d, e, amt))
    if not dated_settled:
        return recurring

    by_cat_dir = defaultdict(list)
    for d, e, amt in dated_settled:
        by_cat_dir[(e["category"], e["direction"])].append((d, e, amt))

    for (cat, direction), rows in by_cat_dir.items():
        if (cat, direction) in covered_pairs or len(rows) < 3:
            continue
        rows.sort(key=lambda x: x[0])
        dates = [d for d, _, _ in rows]
        diffs = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
        monthly_diffs = [d for d in diffs if 25 <= d <= 35]
        if len(monthly_diffs) < max(2, int(0.6 * len(diffs))):
            continue
        latest_event = rows[-1][1]
        desc = (latest_event.get("description") or "").lower()
        if direction == "credit" and any(w in desc for w in STOP_WORDS):
            continue
        synthetic_amount = round(statistics.median(amt for _, _, amt in rows), 2)
        if synthetic_amount <= 0:
            continue
        recurring.append({
            "category": cat, "direction": direction,
            "amount": synthetic_amount,
            "day_of_month": max(1, min(28, int(round(statistics.median(d.day for d in dates))))),
            "flexibility": latest_event["flexibility"],
            "minimum_allowed_amount": to_float(latest_event["minimum_allowed_amount"]),
            "event_id": latest_event["event_id"],
            "occurrences": len(rows),
        })
    return recurring


def generate_future_events(recurring, start_date, end_date, spending_changes=None):
    spending_changes = spending_changes or {}
    future = []
    current = start_date.replace(day=1)
    while current <= end_date:
        for r in recurring:
            amount = r["amount"]
            if r["event_id"] in spending_changes:
                new_amt = spending_changes[r["event_id"]]
                if new_amt == 0:
                    continue
                amount = new_amt
            try:
                event_date = current.replace(day=r["day_of_month"])
            except ValueError:
                continue
            if start_date <= event_date <= end_date:
                future.append({
                    "date": event_date, "amount": amount,
                    "direction": r["direction"], "category": r["category"],
                    "event_id": r["event_id"], "flexibility": r["flexibility"],
                    "minimum_allowed_amount": r["minimum_allowed_amount"],
                })
        if current.month == 12:
            current = current.replace(year=current.year + 1, month=1)
        else:
            current = current.replace(month=current.month + 1)
    return future


def get_future_events(events, start_date, end_date):
    result = []
    reserve_window_start = start_date - timedelta(days=3)
    for e in events:
        status = e["status"]
        direction = e["direction"]
        if status in ("cancelled", "failed", "unrealized"):
            continue
        if direction == "non_cash":
            continue
        if status == "pending" and direction == "credit":
            continue
        if status not in ("pending", "scheduled"):
            continue
        d = parse_date(e["settlement_date"]) or parse_date(e["event_date"])
        if d is None or d > end_date:
            continue
        if d < start_date:
            if not (status == "pending" and direction == "debit" and d >= reserve_window_start):
                continue
            d = start_date
        amt = to_float(e["amount"])
        if amt is None:
            continue
        result.append({
            "date": d, "amount": amt, "direction": direction,
            "category": e["category"], "event_id": e["event_id"],
            "flexibility": e["flexibility"],
            "minimum_allowed_amount": to_float(e["minimum_allowed_amount"]),
        })
    return result


def forecast_balance(profile, recurring, events, request_date, days=90,
                     extra_payments=None, spending_changes=None):
    start = request_date
    end = request_date + timedelta(days=days)
    balance = balance_at_date(profile, events, request_date)
    minimum = float(profile["minimum_balance_to_keep"])
    future = generate_future_events(recurring, start, end, spending_changes)
    future += get_future_events(events, start, end)
    future.sort(key=lambda x: x["date"])
    by_date = defaultdict(list)
    for ev in future:
        by_date[ev["date"]].append(ev)
    if extra_payments:
        for (d, amt) in extra_payments:
            by_date[d].append({
                "date": d, "amount": amt, "direction": "debit",
                "category": "REQUEST", "event_id": "REQUEST",
                "flexibility": "fixed", "minimum_allowed_amount": None,
            })
    min_seen = balance
    safe = True
    daily = {}
    current = start
    while current <= end:
        for ev in by_date.get(current, []):
            if ev["direction"] == "credit":
                balance += ev["amount"]
            else:
                balance -= ev["amount"]
        daily[current] = balance
        if balance < min_seen:
            min_seen = balance
        if balance < minimum:
            safe = False
        current += timedelta(days=1)
    return min_seen, daily, safe, minimum


def with_safety_buffer(profile):
    buffered = dict(profile)
    base_minimum = float(profile["minimum_balance_to_keep"])
    buffered["minimum_balance_to_keep"] = str(base_minimum * (1.0 + SAFETY_BUFFER_RATIO))
    return buffered


def compute_amount_safe_to_pay(profile, recurring, events, req_date,
                               requested_amount, days=90, spending_changes=None):
    buffered_profile = with_safety_buffer(profile)
    lo, hi = 0.0, float(requested_amount)
    best = 0.0
    for _ in range(40):
        mid = (lo + hi) / 2
        _, _, safe, _ = forecast_balance(
            buffered_profile, recurring, events, req_date, days=days,
            extra_payments=[(req_date, mid)],
            spending_changes=spending_changes,
        )
        if safe:
            best = mid
            lo = mid
        else:
            hi = mid
    return round(best, 2)


def earliest_full_payment_date(profile, recurring, events, req_date,
                                requested_amount, days=90, spending_changes=None):
    buffered_profile = with_safety_buffer(profile)
    for offset in range(0, days + 1):
        d = req_date + timedelta(days=offset)
        _, _, safe, _ = forecast_balance(
            buffered_profile, recurring, events, req_date, days=days,
            extra_payments=[(d, requested_amount)],
            spending_changes=spending_changes,
        )
        if safe:
            return d
    return None


def try_spending_changes(profile, recurring, events, req_date,
                         requested_amount, desired_date):
    flexible = [r for r in recurring
                if r["flexibility"] in ("stoppable", "reducible", "flexible", "reducible_or_stoppable")
                and r["direction"] == "debit"]
    if not flexible:
        return False, {}, "none"
    flexible.sort(key=lambda r: -r["amount"])

    def changes_to_str(changes):
        parts = []
        for r in flexible:
            eid = r["event_id"]
            if eid not in changes:
                continue
            val = changes[eid]
            if val == 0:
                parts.append(f"stop:{eid}")
            else:
                parts.append(f"reduce_to:{eid}:{fmt_amount(val)}")
        return "|".join(parts) if parts else "none"

    candidates = []
    stop_top3 = {r["event_id"]: 0 for r in flexible[:3]}
    if stop_top3:
        candidates.append(stop_top3)
    for r in flexible[:5]:
        candidates.append({r["event_id"]: 0})
        min_allowed = r["minimum_allowed_amount"]
        if min_allowed is not None and min_allowed < r["amount"]:
            candidates.append({r["event_id"]: min_allowed})
    for a, b in combinations(flexible[:5], 2):
        combo = {a["event_id"]: 0}
        min_b = b["minimum_allowed_amount"]
        if min_b is not None and min_b < b["amount"]:
            combo[b["event_id"]] = min_b
            candidates.append(combo)

    seen = set()
    for changes in candidates:
        key = tuple(sorted(changes.items()))
        if key in seen:
            continue
        seen.add(key)
        amount_safe = compute_amount_safe_to_pay(
            profile, recurring, events, req_date, requested_amount,
            spending_changes=changes,
        )
        if amount_safe >= requested_amount:
            return True, changes, changes_to_str(changes)
    return False, {}, "none"


def decide_request(profile, recurring, events, request, options_for_req):
    req_date = parse_date(request["request_date"])
    requested_amount = float(request["requested_amount"])
    desired_date = parse_date(request["desired_completion_date"])
    allows_partial = request["allows_partial_payment"].lower() == "true"
    accepted_methods = [m.strip() for m in
                        profile["payment_methods_user_will_consider"].split("|")
                        if m.strip()]
    balance_start = balance_at_date(profile, events, req_date)
    minimum = float(profile["minimum_balance_to_keep"])
    cur = profile["home_currency"]

    amount_safe = compute_amount_safe_to_pay(
        profile, recurring, events, req_date, requested_amount
    )
    earliest_full = earliest_full_payment_date(
        profile, recurring, events, req_date, requested_amount
    )

    if amount_safe >= requested_amount and "full_payment" in accepted_methods:
        expl = (f"Pay {cur} {fmt_amount(requested_amount)} today. "
                f"Starting balance {fmt_amount(balance_start)}, minimum required "
                f"{fmt_amount(minimum)}; the 90-day forecast stays above the minimum.")
        return {"amount_safe_to_pay": requested_amount,
                "affordability_status": "affordable_now",
                "recommended_payment_method": "full_payment",
                "payment_plan": f"{req_date}:{fmt_amount(requested_amount)}",
                "earliest_date_for_full_payment": str(req_date),
                "spending_changes_needed": "none",
                "decision_explanation": expl}

    if (allows_partial and "partial_payment" in accepted_methods
            and 0 < amount_safe < requested_amount
            and earliest_full and earliest_full <= desired_date):
        remaining = requested_amount - amount_safe
        plan_str = f"{req_date}:{fmt_amount(amount_safe)}|{earliest_full}:{fmt_amount(remaining)}"
        expl = (f"Pay {cur} {fmt_amount(amount_safe)} today and the remaining "
                f"{fmt_amount(remaining)} on {earliest_full}. Completes by deadline "
                f"{desired_date} while keeping balance above {fmt_amount(minimum)}.")
        return {"amount_safe_to_pay": amount_safe,
                "affordability_status": "affordable_with_plan",
                "recommended_payment_method": "partial_payment",
                "payment_plan": plan_str,
                "earliest_date_for_full_payment": str(earliest_full),
                "spending_changes_needed": "none",
                "decision_explanation": expl}

    if "installments" in accepted_methods and options_for_req:
        for opt in options_for_req:
            if opt["payment_method"] != "installments":
                continue
            n = int(opt["number_of_payments"])
            start = parse_date(opt["first_payment_date"])
            freq = int(opt["payment_frequency_days"]) if opt["payment_frequency_days"] else 30
            amt = float(opt["payment_amount"])
            schedule = [(start + timedelta(days=i * freq), amt) for i in range(n)]
            buffered_profile = with_safety_buffer(profile)
            _, _, safe, _ = forecast_balance(
                buffered_profile, recurring, events, req_date, days=90,
                extra_payments=schedule
            )
            if safe and schedule[-1][0] <= desired_date:
                plan_str = "|".join(f"{d}:{fmt_amount(a)}" for d, a in schedule)
                expl = (f"Use {n} installments of {cur} {fmt_amount(amt)}, starting {start}. "
                        f"Final payment {schedule[-1][0]} is on/before deadline {desired_date}, "
                        f"keeping balance above {fmt_amount(minimum)}.")
                return {"amount_safe_to_pay": amount_safe,
                        "affordability_status": "affordable_with_plan",
                        "recommended_payment_method": "installments",
                        "payment_plan": plan_str,
                        "earliest_date_for_full_payment": str(earliest_full) if earliest_full else "",
                        "spending_changes_needed": "none",
                        "decision_explanation": expl}

    success, changes_dict, changes_str = try_spending_changes(
        profile, recurring, events, req_date, requested_amount, desired_date
    )
    if success:
        plan_str = f"{req_date}:{fmt_amount(requested_amount)}"
        expl = (f"Stop or reduce flexible expenses ({changes_str}), then pay "
                f"{cur} {fmt_amount(requested_amount)} today. This keeps the "
                f"balance above {fmt_amount(minimum)}.")
        return {"amount_safe_to_pay": amount_safe,
                "affordability_status": "affordable_with_plan",
                "recommended_payment_method": "full_payment",
                "payment_plan": plan_str,
                "earliest_date_for_full_payment": str(earliest_full) if earliest_full else str(req_date),
                "spending_changes_needed": changes_str,
                "decision_explanation": expl}

    if earliest_full and "full_payment" in accepted_methods:
        target = desired_date if desired_date else earliest_full
        plan_str = f"{target}:{fmt_amount(requested_amount)}"
        expl = (f"Wait until {target}, then pay {cur} "
                f"{fmt_amount(requested_amount)} in full. Paying earlier would "
                f"take the balance below the {fmt_amount(minimum)} minimum.")
        return {"amount_safe_to_pay": amount_safe,
                "affordability_status": "affordable_later",
                "recommended_payment_method": "wait",
                "payment_plan": plan_str,
                "earliest_date_for_full_payment": str(target),
                "spending_changes_needed": "none",
                "decision_explanation": expl}

    expl = (f"Do not proceed with this {cur} {fmt_amount(requested_amount)} request. "
            f"Although {fmt_amount(amount_safe)} is safe today, the full amount "
            f"cannot be completed safely by {desired_date} without dropping below "
            f"the {fmt_amount(minimum)} minimum.")
    return {"amount_safe_to_pay": amount_safe,
            "affordability_status": "not_affordable",
            "recommended_payment_method": "not_recommended",
            "payment_plan": "none",
            "earliest_date_for_full_payment": "",
            "spending_changes_needed": "none",
            "decision_explanation": expl}


if __name__ == "__main__":
    data = load_all()
    profiles = profile_by_user(data["profiles"])
    events_by_user = group_events_by_user(data["events"])
    options_by_req = group_options_by_request(data["options"])
    messages = data["messages"]

    print("\n=== TESTING ON SAMPLES ===")
    ok_status = 0
    ok_method = 0
    for s in data["samples"]:
        uid = s["user_id"]
        rid = s["request_id"]
        profile = profiles[uid]
        events = events_by_user[uid]
        recurring = detect_recurring(events)
        recurring = apply_message_salary_override(recurring, messages, uid)
        opts = options_by_req.get(rid, [])
        result = decide_request(profile, recurring, events, s, opts)
        if result['affordability_status'] == s['affordability_status']:
            ok_status += 1
        if result['recommended_payment_method'] == s['recommended_payment_method']:
            ok_method += 1
    print(f"  Status matches:  {ok_status}/{len(data['samples'])}")
    print(f"  Method matches:  {ok_method}/{len(data['samples'])}")

    OUTPUT_COLUMNS = [
        "request_id", "amount_safe_to_pay", "affordability_status",
        "recommended_payment_method", "payment_plan",
        "earliest_date_for_full_payment", "spending_changes_needed",
        "decision_explanation",
    ]
    with open("output.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS)
        writer.writeheader()
        for i, req in enumerate(data["requests"]):
            uid = req["user_id"]
            rid = req["request_id"]
            profile = profiles.get(uid)
            events = events_by_user.get(uid, [])
            opts = options_by_req.get(rid, [])
            if profile is None:
                writer.writerow({
                    "request_id": rid, "amount_safe_to_pay": 0,
                    "affordability_status": "not_affordable",
                    "recommended_payment_method": "not_recommended",
                    "payment_plan": "none", "earliest_date_for_full_payment": "",
                    "spending_changes_needed": "none",
                    "decision_explanation": "Missing user profile.",
                })
                continue
            recurring = detect_recurring(events)
            recurring = apply_message_salary_override(recurring, messages, uid)
            result = decide_request(profile, recurring, events, req, opts)
            writer.writerow({"request_id": rid, **result})
            if (i + 1) % 50 == 0:
                print(f"  Processed {i + 1}/250")
    print("\nDone. output.csv written.")