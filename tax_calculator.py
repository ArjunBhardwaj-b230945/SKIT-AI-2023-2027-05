"""
tax_calculator.py
Deterministic income-tax calculator (the LLM never does the arithmetic).

Scope: resident individual, salary + other income at normal slab rates, new vs old regime,
standard deduction, 87A rebate (+ marginal relief), surcharge (+ marginal relief), 4% cess.
NOT covered: capital gains, ESOP perquisites, arrears relief (89), non-residents, AMT.
Slab figures live in tax_slabs.json - edit it when the law changes.
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import re
from typing import Dict, List, Optional

SLAB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tax_slabs.json")
DEDUCTION_KEYS = ("80C", "80D", "80CCD1B", "80CCD2", "home_loan_interest", "hra_exemption",
                  "professional_tax", "other")
SCOPE_NOTE = ("Estimate for a resident individual: salary and other income at slab rates only. "
              "Capital gains, ESOP perquisites, arrears relief and non-residents are not covered.")


# ---------------------------------------------------------------- helpers
def load_config(path: str = SLAB_FILE) -> Dict:
    with open(path, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)
    for fy, entry in list(cfg["fy"].items()):  # resolve "same_as"
        if "same_as" in entry:
            base = copy.deepcopy(cfg["fy"][entry["same_as"]])
            base.update({k: v for k, v in entry.items() if k != "same_as"})
            cfg["fy"][fy] = base
    return cfg


def current_fy(today: Optional[datetime.date] = None) -> str:
    d = today or datetime.date.today()
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def inr(n: float) -> str:
    n = int(round(n))
    sign, s = ("-" if n < 0 else ""), str(abs(n))
    if len(s) <= 3:
        return f"{sign}₹{s}"
    head, tail, parts = s[:-3], s[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return f"{sign}₹{','.join(parts + [tail])}"


def round10(x: float) -> int:
    """Sections 288A/288B: nearest ten rupees, 5 rounds up."""
    return int((x + 5) // 10 * 10)


def _num(x, hi: float = 1e11) -> Optional[float]:
    if isinstance(x, bool) or x is None:
        return None
    try:
        v = float(str(x).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None
    return v if 0 <= v <= hi and v == v else None


# ---------------------------------------------------------------- input validation
def normalize_calc_request(d) -> Optional[Dict]:
    """Validate a calc request (from the LLM rewriter or the regex fallback). None if unusable."""
    if not isinstance(d, dict):
        return None
    gross = _num(d.get("gross_salary"))
    if not gross or gross <= 0:
        return None
    assumptions: List[str] = []
    if str(d.get("salary_period", "annual")).lower().startswith("month"):
        gross *= 12
        assumptions.append("Salary given per month was annualised (x12).")
    fy = d.get("fy") if isinstance(d.get("fy"), str) and re.fullmatch(r"\d{4}-\d{2}", d["fy"]) else None
    if not fy:
        fy = current_fy()
        assumptions.append(f"Financial year not stated; used the current year {fy}.")
    regime = d.get("regime") if d.get("regime") in ("new", "old", "both") else "both"
    age = _num(d.get("age"), 120)
    if age is None:
        age = 30
        assumptions.append("Age not stated; assumed below 60 (old-regime slabs).")
    ded = {}
    for k, v in (d.get("deductions") or {}).items():
        if k in DEDUCTION_KEYS and _num(v) is not None and _num(v) > 0:
            ded[k] = _num(v)
    metro = d.get("metro") if isinstance(d.get("metro"), bool) else None
    return {"gross_salary": gross, "fy": fy, "regime": regime, "age": int(age),
            "other_income": _num(d.get("other_income")) or 0.0, "basic_salary": _num(d.get("basic_salary")),
            "hra_received": _num(d.get("hra_received")), "rent_paid": _num(d.get("rent_paid")),
            "metro": metro, "deductions": ded, "assumptions": assumptions}


# ---------------------------------------------------------------- core maths
def slab_tax(income: float, slabs: List) -> (float, List[Dict]):
    total, rows, prev = 0.0, [], 0.0
    for upper, rate in slabs:
        top = income if upper is None else min(income, upper)
        if top > prev:
            amt = top - prev
            rows.append({"from": prev, "to": top, "rate": rate, "tax": round(amt * rate, 2)})
            total += amt * rate
        if upper is None or income <= upper:
            break
        prev = upper
    return round(total, 2), rows


def _surcharge(base: float, income: float, tiers, cap: float, tax_fn) -> Dict:
    def rate_for(x):
        r = 0.0
        for thr, rt in tiers:
            if x > thr:
                r = rt
        return min(r, cap)
    rate = rate_for(income)
    total, relief = base * (1 + rate), 0.0
    if rate > 0:
        thr = max(t for t, _ in tiers if income > t)
        limit = tax_fn(thr) * (1 + rate_for(thr)) + (income - thr)
        if total > limit:
            relief, total = total - limit, limit
    return {"rate": rate, "surcharge": round(total - base, 2), "marginal_relief": round(relief, 2),
            "tax_with_surcharge": round(total, 2)}


def hra_exemption(basic: float, hra: float, rent_annual: float, metro: bool) -> float:
    return max(0.0, min(hra, rent_annual - 0.10 * basic, (0.5 if metro else 0.4) * basic))


def _finish(base_after_rebate: float, taxable: float, cfg: Dict, rcfg: Dict, tax_fn) -> Dict:
    sur = _surcharge(base_after_rebate, taxable, cfg["surcharge_tiers"], rcfg["surcharge_cap"], tax_fn)
    cess = round(sur["tax_with_surcharge"] * cfg["cess"], 2)
    return {"surcharge_rate": sur["rate"], "surcharge": sur["surcharge"],
            "surcharge_marginal_relief": sur["marginal_relief"],
            "tax_before_cess": sur["tax_with_surcharge"], "cess": cess,
            "total_tax": round10(sur["tax_with_surcharge"] + cess)}


def _new_regime(inp: Dict, fycfg: Dict, cfg: Dict) -> Dict:
    r, ded, notes = fycfg["new"], inp["deductions"], []
    gross_income = inp["gross_salary"] + inp["other_income"]
    std = min(r["standard_deduction"], inp["gross_salary"])
    nps = ded.get("80CCD2", 0.0)
    if nps and inp["basic_salary"]:
        cap = r["employer_nps_pct_of_basic"] * inp["basic_salary"]
        if nps > cap:
            notes.append(f"Employer NPS (80CCD(2)) limited to {int(r['employer_nps_pct_of_basic']*100)}% of basic.")
            nps = cap
    elif nps:
        notes.append("Employer NPS allowed in full because basic salary was not given (limit is 14% of basic).")
    disallowed = {k: v for k, v in ded.items() if k not in ("80CCD2",)}
    if disallowed:
        notes.append("Not allowed in the new regime: " + ", ".join(disallowed) + ".")
    taxable = round10(max(0.0, gross_income - std - nps))
    tax_fn = lambda x: slab_tax(x, r["slabs"])[0]
    tax, rows = slab_tax(taxable, r["slabs"])
    rebate = relief87 = 0.0
    if taxable <= r["rebate_limit"]:
        rebate = min(tax, r["rebate_max"])
    else:
        excess = taxable - r["rebate_limit"]
        if tax > excess:
            relief87 = tax - excess
    after = tax - rebate - relief87
    out = _finish(after, taxable, cfg, r, tax_fn)
    return {"regime": "new", "gross_income": gross_income, "standard_deduction": std,
            "other_deductions": {"80CCD2": nps} if nps else {}, "taxable_income": taxable, "slab_rows": rows,
            "tax_before_rebate": tax, "rebate_87a": rebate, "rebate_marginal_relief": relief87,
            "tax_after_rebate": after, "notes": notes, **out}


def _old_regime(inp: Dict, fycfg: Dict, cfg: Dict) -> Dict:
    r, ded, notes = fycfg["old"], inp["deductions"], []
    caps = r["caps"]
    std = min(r["standard_deduction"], inp["gross_salary"])
    ptax = ded.get("professional_tax", 0.0)
    hra = ded.get("hra_exemption", 0.0)
    if not hra and inp["basic_salary"] and inp["hra_received"] and inp["rent_paid"]:
        metro = inp["metro"]
        if metro is None:
            metro = False
            notes.append("City type not given for HRA; assumed non-metro (40% of basic).")
        hra = hra_exemption(inp["basic_salary"], inp["hra_received"], inp["rent_paid"], metro)
    salary_income = max(0.0, inp["gross_salary"] - std - ptax - hra)
    hp_loss = min(ded.get("home_loan_interest", 0.0), caps["home_loan_interest"])
    if ded.get("home_loan_interest", 0.0) > caps["home_loan_interest"]:
        notes.append("Home-loan interest limited to ₹2,00,000 (self-occupied).")
    gti = max(0.0, salary_income + inp["other_income"] - hp_loss)
    allowed = {}
    for k in ("80C", "80CCD1B", "80D"):
        if ded.get(k):
            allowed[k] = min(ded[k], caps[k])
            if ded[k] > caps[k]:
                notes.append(f"{k} limited to {inr(caps[k])}.")
    nps = ded.get("80CCD2", 0.0)
    if nps and inp["basic_salary"]:
        nps = min(nps, r["employer_nps_pct_of_basic"] * inp["basic_salary"])
    if nps:
        allowed["80CCD2"] = nps
    if ded.get("other"):
        allowed["other"] = ded["other"]
    vi_a = min(sum(allowed.values()), gti)
    taxable = round10(max(0.0, gti - vi_a))
    age = inp["age"]
    slabs = r["slabs"]["super_senior" if age >= 80 else "senior" if age >= 60 else "below60"]
    tax_fn = lambda x: slab_tax(x, slabs)[0]
    tax, rows = slab_tax(taxable, slabs)
    rebate = min(tax, r["rebate_max"]) if taxable <= r["rebate_limit"] else 0.0
    after = tax - rebate
    out = _finish(after, taxable, cfg, r, tax_fn)
    return {"regime": "old", "gross_income": inp["gross_salary"] + inp["other_income"], "standard_deduction": std,
            "other_deductions": {**allowed, **({"professional_tax": ptax} if ptax else {}),
                                 **({"hra_exemption": hra} if hra else {}),
                                 **({"home_loan_interest": hp_loss} if hp_loss else {})},
            "taxable_income": taxable, "slab_rows": rows, "tax_before_rebate": tax, "rebate_87a": rebate,
            "rebate_marginal_relief": 0.0, "tax_after_rebate": after, "notes": notes, **out}


def compute_tax(request: Dict, config: Optional[Dict] = None) -> Dict:
    inp = normalize_calc_request(request) if "assumptions" not in request else request
    if inp is None:
        raise ValueError("gross_salary is required")
    cfg = config or load_config()
    warnings, assumptions = [], list(inp["assumptions"])
    fy = inp["fy"]
    if fy not in cfg["fy"]:
        used = sorted(cfg["fy"])[-1]
        warnings.append(f"FY {fy} is not in tax_slabs.json; used FY {used} figures.")
        fy = used
    fycfg = cfg["fy"][fy]
    res: Dict[str, Dict] = {}
    if inp["regime"] in ("new", "both"):
        res["new"] = _new_regime(inp, fycfg, cfg)
    if inp["regime"] in ("old", "both"):
        res["old"] = _old_regime(inp, fycfg, cfg)
    for r in res.values():
        r["monthly_tax"] = r["total_tax"] / 12
        r["effective_rate_pct"] = round(100 * r["total_tax"] / r["gross_income"], 2) if r["gross_income"] else 0.0
        r["income_after_tax"] = r["gross_income"] - r["total_tax"]
        r["monthly_income_after_tax"] = r["income_after_tax"] / 12
    better = saving = None
    if len(res) == 2:
        n, o = res["new"]["total_tax"], res["old"]["total_tax"]
        better, saving = ("same", 0) if n == o else (("new", o - n) if n < o else ("old", n - o))
        if o and not inp["deductions"]:
            assumptions.append("No old-regime deductions (80C, HRA, 80D...) were given, so the old regime "
                               "looks worse than it may really be for you.")
    return {"fy": fy, "ay": fycfg["ay"], "slab_verified": bool(fycfg.get("verified")),
            "slab_note": fycfg.get("verified_note", ""), "slab_sources": fycfg.get("sources", []),
            "inputs": {k: v for k, v in inp.items() if k != "assumptions"}, "assumptions": assumptions,
            "warnings": warnings, "regimes": res, "better_regime": better, "saving": saving, "scope_note": SCOPE_NOTE}


# ---------------------------------------------------------------- presentation
def format_result(res: Dict) -> str:
    L = [f"**Income tax estimate - FY {res['fy']} (AY {res['ay']})**",
         f"Gross salary: {inr(res['inputs']['gross_salary'])}"
         + (f" | Other income: {inr(res['inputs']['other_income'])}" if res["inputs"]["other_income"] else "")]
    for key, label in (("new", "New regime"), ("old", "Old regime")):
        r = res["regimes"].get(key)
        if not r:
            continue
        L += ["", f"**{label}**", f"- Standard deduction: {inr(r['standard_deduction'])}"]
        for k, v in r["other_deductions"].items():
            L.append(f"- Deduction {k}: {inr(v)}")
        L.append(f"- Taxable income: {inr(r['taxable_income'])}")
        for row in r["slab_rows"]:
            L.append(f"  - {inr(row['from'])} to {inr(row['to'])} @ {row['rate']*100:g}% = {inr(row['tax'])}")
        L.append(f"- Tax on slabs: {inr(r['tax_before_rebate'])}")
        if r["rebate_87a"]:
            L.append(f"- Rebate u/s 87A: -{inr(r['rebate_87a'])}")
        if r["rebate_marginal_relief"]:
            L.append(f"- Marginal relief (87A): -{inr(r['rebate_marginal_relief'])}")
        if r["surcharge_rate"]:
            L.append(f"- Surcharge @ {r['surcharge_rate']*100:g}%: {inr(r['surcharge'])}"
                     + (f" (after marginal relief of {inr(r['surcharge_marginal_relief'])})" if r["surcharge_marginal_relief"] else ""))
        L += [f"- Health & education cess @ 4%: {inr(r['cess'])}",
              f"- **Total tax: {inr(r['total_tax'])}** (about {inr(r['monthly_tax'])}/month, {r['effective_rate_pct']}% of income)",
              f"- Income after tax: {inr(r['income_after_tax'])} (about {inr(r['monthly_income_after_tax'])}/month, "
              "before PF and other salary deductions)"]
        L += [f"- Note: {n}" for n in r["notes"]]
    if res["better_regime"] in ("new", "old"):
        L += ["", f"**{res['better_regime'].title()} regime is cheaper by {inr(res['saving'])}** with the inputs given."]
    elif res["better_regime"] == "same":
        L += ["", "Both regimes give the same tax with the inputs given."]
    if res["assumptions"] or res["warnings"]:
        L += ["", "**Assumptions / warnings**"] + [f"- {a}" for a in res["assumptions"] + res["warnings"]]
    if not res["slab_verified"]:
        L += ["", f"- Slab data for FY {res['fy']} is not yet marked as officially verified: {res['slab_note']}"]
    L += ["", f"_{res['scope_note']}_"]
    return "\n".join(L)


# ---------------------------------------------------------------- regex fallback (used when no LLM)
_AMT = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|lpa|l|k|thousand)?\b", re.I)
_UNIT = {"crore": 1e7, "crores": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "lpa": 1e5,
         "l": 1e5, "k": 1e3, "thousand": 1e3}
_KEY = re.compile(r"salary|ctc|income|package|earn|gross|lpa|take[- ]?home|in[- ]hand", re.I)
_INTENT = re.compile(r"\b(tax|tds)\b", re.I)


def _amounts(text: str):
    for m in _AMT.finditer(text):
        v = float(m.group(1).replace(",", "")) * _UNIT.get((m.group(2) or "").lower(), 1)
        yield m, v


def extract_calc_from_text(text: str) -> Optional[Dict]:
    """Best-effort parse of 'my salary is 18 lakh, how much tax?' without an LLM."""
    if not _INTENT.search(text):
        return None
    gross, period = None, "annual"
    for m, v in _amounts(text):
        window = text[max(0, m.start() - 30): m.end() + 30]
        if v >= 10000 and _KEY.search(window):
            gross = v
            after = text[m.end(): m.end() + 25].lower()
            if re.search(r"month|/m\b|\bpm\b|monthly", after) or re.search(r"month|monthly", window.lower()):
                period = "monthly"
            break
    if gross is None:
        return None
    d: Dict = {"gross_salary": gross, "salary_period": period, "deductions": {}}
    t = text.lower()
    d["regime"] = "old" if "old regime" in t else "new" if "new regime" in t else "both"
    if "super senior" in t:
        d["age"] = 85
    elif "senior" in t:
        d["age"] = 65
    amt = r"(\d+(?:,\d+)*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l|k)?"
    for key, pat in (("80C", r"80\s*c"), ("80D", r"80\s*d"), ("80CCD1B", r"80\s*ccd\s*\(?1b\)?|nps"),
                     ("home_loan_interest", r"home\s*loan"), ("hra_exemption", r"hra\s+exemption")):
        # amount directly BEFORE ("1.5 lakh in 80C") is tried first, then directly AFTER ("80C of 1.5 lakh");
        # only filler words may sit between them, so one item can never grab the next item's amount
        gap = r"(?:\s|of|is|are|=|:|-|about|around|approx\.?|rs\.?|₹|inr)*"
        m = (re.search(amt + r"\s*(?:in|on|under|for|towards|of|invested in)?\s*(?:section\s*)?(?:" + pat + r")\b", t)
             or re.search(r"(?:" + pat + r")\b" + gap + amt, t))
        if m:
            d["deductions"][key] = float(m.group(1).replace(",", "")) * _UNIT.get(m.group(2) or "", 1)
    return normalize_calc_request(d)
