#!/usr/bin/env python3
"""Daily job-data builder. Writes data/jobs.json. Never wipes data when a source fails."""
import json, os, re, sys, datetime as dt
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA, MANUAL, UPDATES = (os.path.join(ROOT, "data", n) for n in ("jobs.json", "manual.json", "updates.json"))
TODAY = dt.date.today()
TODAY_S = TODAY.isoformat()
HDR = {"User-Agent": "Mozilla/5.0 (compatible; KeralaJobAlertsBot/1.0)"}
EXCL = re.compile(r"deputation|absorption|by[- ]transfer|\btransfer\b|\bB/T\b|departmental|in[- ]service|foreign service|apprentice|intern(ship)?\b", re.I)
EDU_RULES = [("assistant professor","grad"),("lecturer","grad"),("civil judge","grad"),("engineer trainee","grad"),
 ("assistant engineer","grad"),("manager","grad"),("chief ","grad"),("company secretary","grad"),("legal officer","grad"),
 ("medical officer","grad"),("accounts officer","grad"),("teacher","grad"),("sub engineer","dip"),("draftsman","dip"),
 ("overseer","dip"),("pharmacist","dip"),("technician","dip"),("technical assistant","dip"),("junior instructor","dip"),
 ("tracer","dip"),("nurse","dip"),("police constable","12"),("excise officer","12"),("fireman","12"),("last grade","10"),
 ("attender","10"),("attendant","10"),("watcher","10"),("ayah","10"),("clerk","10"),("typist","10"),("driver","10"),
 ("store keeper","10"),("salesman","10"),("lascar","10"),("mason","10"),("caulker","10"),("electrician","10")]
CATS = {"kpsc","kpsu","court","central","ssc","isro","drdo","cpsu"}

def log(*a): print(*a, file=sys.stderr, flush=True)
def get(url):
    r = requests.get(url, headers=HDR, timeout=40); r.raise_for_status(); return r
def dmy(s):
    m = re.search(r"(\d{2})-(\d{2})-(\d{4})", s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None
def edu(title):
    t = title.lower()
    for k, v in EDU_RULES:
        if k in t: return v
    return ""
def syl(job):
    t = job["t"].lower()
    if job["c"] in ("kpsc", "kpsu"): return "kmgr" if job["c"] == "kpsu" and job["e"] == "grad" else ("kpsu" if job["c"] == "kpsu" else "kdeg")
    if job["c"] == "court": return "judge" if "judge" in t else "court"
    if re.search(r"engineer|scientist|technical|technician|trainee", t): return "tech"
    return "gen"

# ---------- Kerala PSC (per-category notifications with PDF links) ----------
def kpsc():
    base = "https://www.keralapsc.gov.in"
    soup = BeautifulSoup(get(base + "/notifications").text, "html.parser")
    pages = []
    for tr in soup.select("table tr"):
        td = tr.find_all("td")
        if len(td) < 3 or not td[0].find("a"): continue
        last = dmy(td[2].get_text())
        if last and last >= TODAY_S: pages.append((urljoin(base, td[0].find("a")["href"]), last, td[0].get_text(strip=True)))
    jobs, seen = [], set()
    for url, last, gtitle in pages[:8]:
        try: s2 = BeautifulSoup(get(url).text, "html.parser")
        except Exception as e: log("kpsc page failed", url, e); continue
        for a in s2.find_all("a", href=True):
            if not a["href"].lower().endswith(".pdf"): continue
            txt = " ".join(a.get_text().split())
            m = re.search(r"\(?\s*Ca\w*\.?\s*No\.?\s*:?\s*([^)]+?)\s*\)?\s*$", txt, re.I)
            if not m: continue
            title, cat = txt[:m.start()].strip(" (-"), m.group(1).strip()
            if not title or EXCL.search(title) or cat in seen: continue
            seen.add(cat)
            job = dict(c="kpsc", o="Kerala PSC", t=title, id="Cat. " + cat, y="P", v="—", p="As per notification", l=last,
                       e=edu(title), n=urljoin(url, a["href"]), a="https://thulasi.psc.kerala.gov.in",
                       x=gtitle.title() + ". Direct recruitment.", src="kpsc")
            job["s"] = syl(job); jobs.append(job)
    return jobs

# ---------- KPESRB (Kerala public enterprises) ----------
def money(x):
    return f"{int(float(x.replace(',',''))):,}"
def kpesrb():
    url = "https://jobs.kpesrb.kerala.gov.in/index.php/LatestNotifications"
    soup = BeautifulSoup(get(url).text, "html.parser")
    links = {}
    for a in soup.find_all("a", href=True):
        m = re.match(r"\s*(\d{3}/20\d\d)\s*-", a.get_text())
        if m: links[m.group(1)] = urljoin(url, a["href"])
    lines = [l.strip() for l in soup.get_text("\n").split("\n") if l.strip()]
    starts = [i for i, l in enumerate(lines) if re.match(r"^\d{3}/20\d\d\s*-\s*\S", l)]
    jobs = []
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else min(i + 10, len(lines))
        m = re.match(r"^(\d{3}/20\d\d)\s*-\s*(.+)$", lines[i])
        parts = [p.strip() for p in m.group(2).split("|")]
        title, org = parts[0], (parts[1] if len(parts) > 1 else None)
        rest = lines[i + 1:end]
        if not org:
            org = next((l for l in rest if not re.match(r"(Post Type|Opening|Consolidated|Pay Scale|http)", l)), "Kerala public enterprise")
        blk = " ".join(rest)
        ty = re.search(r"Post Type\s*:\s*(Permanent|Contract)", blk, re.I)
        cl = re.search(r"Closing on\s*(\d{2}-\d{2}-\d{4})", blk)
        pay = re.search(r"(Consolidated|Pay Scale)\s*:\s*([\d.,]+)(?:\s*-\s*([\d.,]+))?", blk)
        if not (ty and cl) or EXCL.search(title): continue
        if pay and pay.group(1) == "Consolidated": ps = f"₹{money(pay.group(2))} consolidated"
        elif pay: ps = f"₹{money(pay.group(2))}–{money(pay.group(3) or pay.group(2))}"
        else: ps = "As per notification"
        job = dict(c="kpsu", o=org, t=title, id="KPESRB " + m.group(1), y=("P" if ty.group(1).lower() == "permanent" else "C"),
                   v="—", p=ps, l=dmy(cl.group(1)), e=edu(title), n=links.get(m.group(1), url),
                   a="https://jobs.kpesrb.kerala.gov.in/index.php/Login/candidatelogin",
                   x="Notified through Kerala Public Enterprises Selection & Recruitment Board.", src="kpesrb")
        job["s"] = syl(job); jobs.append(job)
    return jobs

# ---------- Optional: Claude + web search for central / courts / ISRO / DRDO / PSUs ----------
SEGMENTS = [
 ("court", "High Court of Kerala and the Supreme Court of India"),
 ("central", "UPSC, SSC, Intelligence Bureau, FCI, central ministries and departments, Railways (RRB), IBPS and public sector banks"),
 ("isro_drdo", "ISRO (all centres incl. VSSC, IIST), DRDO, BARC/DAE, CSIR and other defence/space organisations"),
 ("cpsu", "central public sector enterprises such as BHEL, NTPC, ONGC, IOCL, BPCL, HPCL, GAIL, SAIL, BEL, HAL, Coal India, BSNL, PowerGrid, NHPC, Cochin Shipyard, FACT, HLL"),
]
PROMPT = """Today is {today}. Use web search on OFFICIAL recruitment pages (prefer .gov.in, .nic.in, .keralacourts.in and the organisation's own careers site) to list vacancies currently open for application from: {what}.
Rules: last date to apply must be on or after {today}. Include only direct / open recruitment. Exclude deputation, absorption, transfer, departmental or LDCE exams, internships, apprenticeships, fellowships and walk-ins. Prefer Kerala-based posts but include all-India ones. At most 15 items. Never guess a date; skip anything whose last date you cannot confirm.
Return ONLY a JSON array (no prose). Each item: {{"cat":"court|central|ssc|isro|drdo|cpsu","org":"","title":"post name","id":"advt/notification no or ''","type":"Permanent|Contract","vacancies":"number or '—'","pay":"","last":"YYYY-MM-DD","edu":"10|12|dip|grad or ''","notif":"https url of official notification or careers page","apply":"https url to apply","note":"one short line"}}. Return [] if none."""

def llm_segment(key, what):
    body = {"model": os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5"), "max_tokens": 6000,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 12}],
            "messages": [{"role": "user", "content": PROMPT.format(today=TODAY_S, what=what)}]}
    r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=400,
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"})
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    a, b = text.find("["), text.rfind("]")
    items = json.loads(text[a:b + 1]) if a >= 0 and b > a else []
    return validate(items, key)

def validate(items, seg):
    out, horizon = [], (TODAY + dt.timedelta(days=400)).isoformat()
    for it in items if isinstance(items, list) else []:
        try:
            last, ty = str(it["last"]), str(it.get("type", ""))
            c = it.get("cat") if it.get("cat") in CATS else "central"
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", last) or not (TODAY_S <= last <= horizon): continue
            if ty not in ("Permanent", "Contract"): continue
            title = str(it["title"])[:140]
            if EXCL.search(title + " " + str(it.get("note", ""))): continue
            n, a = str(it.get("notif", "")), str(it.get("apply", "")) or str(it.get("notif", ""))
            if not (n.startswith("https://") and a.startswith("https://")): continue
            e = it.get("edu") if it.get("edu") in ("10", "12", "dip", "grad") else ""
            job = dict(c=c, o=str(it["org"])[:80], t=title, id=str(it.get("id") or "See notification")[:60], y=ty[0],
                       v=str(it.get("vacancies") or "—")[:20], p=str(it.get("pay") or "As per notification")[:60], l=last, e=e,
                       n=n, a=a, x=str(it.get("note", ""))[:200], src="ai", seg=seg)
            job["s"] = syl(job); out.append(job)
        except Exception: continue
    return out

# ---------- merge ----------
def key(j): return (re.sub(r"\W+", "", j["t"].lower()), j["l"])
def load(p, default):
    try:
        with open(p, encoding="utf-8") as f: return json.load(f)
    except Exception: return default

def main():
    prev = load(DATA, {}); pj = prev.get("jobs", [])
    status, out = {}, []
    for name, fn in (("kpsc", kpsc), ("kpesrb", kpesrb)):
        try: fresh = fn()
        except Exception as e: log(name, "FAILED:", e); fresh = None
        if fresh: out += fresh; status[name] = f"ok ({len(fresh)})"
        else: out += [j for j in pj if j.get("src") == name]; status[name] = "kept previous" if fresh is None else "kept previous (empty)"
    fresh_cats = {"kpsc"} if status["kpsc"].startswith("ok") else set()
    if status["kpesrb"].startswith("ok"): fresh_cats.add("kpsu")
    ai_prev = [j for j in pj if j.get("src") == "ai"]
    run_ai = os.environ.get("ANTHROPIC_API_KEY") and (TODAY.weekday() in (0, 3) or os.environ.get("FORCE_LLM") == "1")
    if run_ai:
        keep = []
        for seg, what in SEGMENTS:
            try:
                res = llm_segment(seg, what); out += res; status["ai:" + seg] = f"ok ({len(res)})"
            except Exception as e:
                log("ai", seg, "FAILED:", e); status["ai:" + seg] = "failed"; keep += [j for j in ai_prev if j.get("seg") == seg]
        out += keep
    else:
        out += ai_prev; status["ai"] = "skipped"
    out += [dict(j, src="manual") for j in load(MANUAL, []) if isinstance(j, dict) and "l" in j and "t" in j]
    out += [j for j in pj if j.get("src") == "seed" and j["c"] not in fresh_cats]
    seen, jobs = set(), []
    old = {key(j): j.get("seen") for j in pj}
    for j in out:
        if j.get("l", "") < TODAY_S or key(j) in seen: continue
        seen.add(key(j)); j["seen"] = old.get(key(j)) or TODAY_S; jobs.append(j)
    # bell: new notifications since last run + closing soon + hand-written updates
    new = [j for j in jobs if key(j) not in old and j["src"] in ("kpsc", "kpesrb", "ai")]
    auto = [a for a in prev.get("auto_updates", []) if a["d"] >= (TODAY - dt.timedelta(days=14)).isoformat()]
    if new and pj:
        for grp in sorted({j["o"] if j["src"] == "ai" else ("Kerala PSC" if j["src"] == "kpsc" else "KPESRB") for j in new}):
            items = [j for j in new if (j["o"] if j["src"] == "ai" else ("Kerala PSC" if j["src"] == "kpsc" else "KPESRB")) == grp]
            auto.append({"d": TODAY_S, "o": grp, "text": f"{len(items)} new notification(s): " + "; ".join(j["t"][:50] for j in items[:4]) + ("…" if len(items) > 4 else ""), "u": items[0]["n"]})
    auto = auto[-10:]
    soon = [j for j in jobs if j["l"] <= (TODAY + dt.timedelta(days=3)).isoformat()]
    ups = [["New", a["d"], a["o"], a["text"], a["u"]] for a in reversed(auto)]
    if soon: ups.insert(0, ["Closing soon", TODAY_S, "All", f"{len(soon)} notification(s) close within 3 days, e.g. " + "; ".join(j["t"][:45] for j in soon[:3]), "https://www.keralapsc.gov.in"])
    ups += load(UPDATES, [])
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump({"updated": TODAY_S, "jobs": jobs, "updates": ups, "auto_updates": auto, "status": status}, f, ensure_ascii=False, indent=1)
    log("status:", status, "| jobs:", len(jobs))

if __name__ == "__main__": main()
