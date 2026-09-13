import os, sys, re, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
os.chdir(ROOT)

spec = importlib.util.spec_from_file_location(
    "agent_main", os.path.join(ROOT, "code", "main.py"))
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

def to_float(s):
    try: return float(s)
    except: return None

def s_amount(p, t):
    p, t = to_float(p), to_float(t)
    if p is None or t is None: return 0.0
    if t == 0: return 1.0 if abs(p) < 0.01 else 0.0
    r = abs(p - t) / max(abs(t), 1e-9)
    if r < 0.001: return 1.0
    if r < 0.05: return 0.7
    if r < 0.20: return 0.4
    return 0.0

def s_exact(p, t): return 1.0 if p == t else 0.0

def s_plan(p, t):
    if p == t: return 1.0
    if p == "none" and t == "none": return 1.0
    if (p == "none") != (t == "none"): return 0.0
    pd = [x.split(":")[0] for x in p.split("|") if x]
    td = [x.split(":")[0] for x in t.split("|") if x]
    return 0.6 if pd == td else 0.0

def s_earliest(p, t):
    if not p and not t: return 1.0
    if not p or not t: return 0.0
    return 1.0 if p == t else 0.0

def s_changes(p, t):
    if p == t: return 1.0
    if p == "none" and t == "none": return 1.0
    if (p == "none") != (t == "none"): return 0.0
    def ids(s):
        out = set()
        for x in s.split("|"):
            parts = x.split(":")
            if len(parts) >= 2: out.add(parts[1])
        return out
    pi, ti = ids(p), ids(t)
    if not ti: return 0.0
    return len(pi & ti) / len(ti) * 0.8

def s_expl(p):
    if not p: return 0.0
    v = 0.0
    if len(p) >= 40: v += 0.3
    if len(p) >= 100: v += 0.2
    if re.search(r'\d', p): v += 0.25
    if re.search(r'\d{4}-\d{2}-\d{2}', p): v += 0.25
    return min(v, 1.0)

data = agent.load_all()
profiles = agent.profile_by_user(data["profiles"])
events_by_user = agent.group_events_by_user(data["events"])
options_by_req = agent.group_options_by_request(data["options"])

samples = data["samples"]
n = len(samples)
tot = dict(amt=0, st=0, m=0, pl=0, e=0, c=0, x=0)
rows = []

for s in samples:
    uid, rid = s["user_id"], s["request_id"]
    profile = profiles[uid]
    events = events_by_user[uid]
    recurring = agent.detect_recurring(events)
    opts = options_by_req.get(rid, [])
    r = agent.decide_request(profile, recurring, events, s, opts)
    a = s_amount(r["amount_safe_to_pay"], s["amount_safe_to_pay"])
    st = s_exact(r["affordability_status"], s["affordability_status"])
    m = s_exact(r["recommended_payment_method"], s["recommended_payment_method"])
    pl = s_plan(r["payment_plan"], s["payment_plan"])
    e = s_earliest(r["earliest_date_for_full_payment"], s["earliest_date_for_full_payment"])
    c = s_changes(r["spending_changes_needed"], s["spending_changes_needed"])
    x = s_expl(r["decision_explanation"])
    tot["amt"] += a; tot["st"] += st; tot["m"] += m; tot["pl"] += pl
    tot["e"] += e; tot["c"] += c; tot["x"] += x
    rows.append((rid, a, st, m, pl, e, c, x))

print("=" * 78)
print("EVALUATION - 25 samples x 6 dimensions (raw score / 25)")
print("=" * 78)
print(f"{'request':<13}{'amt':>6}{'status':>8}{'method':>8}{'plan':>7}{'early':>7}{'chg':>7}{'expl':>7}")
print("-" * 78)
for r in rows:
    print(f"{r[0]:<13}{r[1]:>6.2f}{r[2]:>8.2f}{r[3]:>8.2f}{r[4]:>7.2f}{r[5]:>7.2f}{r[6]:>7.2f}{r[7]:>7.2f}")
print("-" * 78)
print(f"{'TOTAL/25':<13}{tot['amt']:>6.2f}{tot['st']:>8.2f}{tot['m']:>8.2f}{tot['pl']:>7.2f}{tot['e']:>7.2f}{tot['c']:>7.2f}{tot['x']:>7.2f}")
print("=" * 78)
print()
print("  RAW COUNTS (out of 25):")
print(f"  amount_safe_to_pay:             {tot['amt']:>5.2f} / 25")
print(f"  affordability_status:           {tot['st']:>5.2f} / 25")
print(f"  recommended_payment_method:     {tot['m']:>5.2f} / 25")
print(f"  payment_plan:                   {tot['pl']:>5.2f} / 25")
print(f"  earliest_date_for_full_payment: {tot['e']:>5.2f} / 25")
print(f"  spending_changes_needed:        {tot['c']:>5.2f} / 25")
print(f"  decision_explanation:           {tot['x']:>5.2f} / 25")
print()
grand = sum(tot.values())
print(f"  OVERALL: {grand:.2f} / {n * 7} (7 dimensions x 25 samples)")
print("=" * 78)