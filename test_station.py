"""Self-check for station.py. Run: python test_station.py"""
import unittest.mock as um
import json, os, re, tempfile, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import station
station.liveness = lambda j: "open"  # tests never reach LinkedIn
from datetime import datetime

tmp = tempfile.mkdtemp()
station.DB, station.LOGOS, station.FILES = os.path.join(tmp, "t.db"), os.path.join(tmp, "logos"), os.path.join(tmp, "files")
os.environ["HOME_CITIES"] = "Leeds"  # the commutable cities, normally from .env
os.environ.pop("PROFILE", None)  # the default scoring profile unless a test picks another
c = station.db()

# --- notifications: SmsForwarder's packed body, direction marks, one-time codes never stored
assert station.ingest_notification(c, {"from": "com.instagram.android",
    "content": "com.instagram.android\nSent a reel to you\nAlex Rivera\nUID：0\n2026-12-06 22:31:55"})
r = c.execute("select title, text from notifications order by id desc limit 1").fetchone()
assert tuple(r) == ("Alex Rivera", "Sent a reel to you")
station.ingest_notification(c, {"from": "com.google.android.calendar", "content": "com.google.android.calendar\n"
    "‎‪23:00–23:15‬‎\n‎‪Water the plants‬‎\nUID：0"})
assert tuple(c.execute("select title, text from notifications order by id desc limit 1").fetchone()) == \
    ("Water the plants", "23:00–23:15")
for t in ("Your bank code is 482913", "Use 123456 to verify", "Approve this login in the app"):
    assert not station.ingest_notification(c, {"app": "com.example.bank", "title": "Bank", "text": t})
assert not station.ingest_notification(c, {"foo": "bar"})


# --- alert emails: job ids from the plain-text body
alert = ("Data Scientist II\nAmazon Science\nBengaluru\nView job: https://www.linkedin.com/comm/jobs/view/4494258571/?tr=1\n"
         "---\nAI Engineer\nJ&J\nView job: https://www.linkedin.com/comm/jobs/view/4495619228/?x\n"
         "again https://www.linkedin.com/jobs/view/4494258571/ and junk jobs/view/449561")
assert station.job_ids(alert) == ["4494258571", "4495619228"]

# --- LinkedIn's public job page
page = """<h2 class="top-card-layout__title topcard__title">Data Analyst</h2>
<a class="topcard__org-name-link topcard__flavor--black-link" href="x">  PSC Biotech&#174; Corporation </a>
<span class="topcard__flavor topcard__flavor--bullet"> Dublin 1, County Dublin, Ireland </span>
<span class="posted-time-ago__text topcard__flavor--metadata">1 week ago</span>
<figcaption class="num-applicants__caption">Over 200 applicants</figcaption>
<img data-delayed-url="https://media.licdn.com/dms/image/v2/C4E/company-logo_100_100/0/1/psc_logo?e=2147&amp;v=beta">
<div class="show-more-less-html__markup relative"><p>We need <strong>SQL</strong>.</p><ul><li>Python</li><li>Power BI</li></ul></div>
<h3 class="description__job-criteria-subheader">Seniority level</h3><span class="description__job-criteria-text">Entry level</span>
<h3 class="description__job-criteria-subheader">Employment type</h3><span class="description__job-criteria-text">Full-time</span>"""
j = station.parse_job_page(page)
assert (j["title"], j["company"], j["location"]) == ("Data Analyst", "PSC Biotech® Corporation", "Dublin 1, County Dublin, Ireland")
assert j["applicants"] == "Over 200 applicants" and j["seniority"] == "Entry level" and j["emp_type"] == "Full-time"
assert "- Python" in j["jd"] and "SQL" in j["jd"] and j["logo_url"].endswith("e=2147&v=beta")

# --- pre-evaluation scoring follows career-ops' brief
assert station.country("Leeds, Scotland, United Kingdom") == "United Kingdom" and station.country("Belfast, Northern Ireland, United Kingdom") == "United Kingdom"
assert station.country("Amsterdam, North Holland, Netherlands") == "Netherlands" and station.country("Bengaluru, Karnataka, India") == "India"
F = dict(archetype="data_analyst", years_required=1, no_sponsorship=False, needs_dutch_or_german=False,
         security_clearance=False, fully_remote=False, high_travel=False, salary_per_year=0, currency="none",
         cv_match=4, missing_tools=[])
job = lambda title, loc, jd="English text": {"title": title, "location": loc, "jd": jd}
s, v, why = station.score_job(job("Data Analyst", "Leeds, Scotland, United Kingdom"), F)
assert v == "PASS" and s >= 4, (s, v)
assert station.score_job(job("Senior Data Scientist", "London, United Kingdom"), F)[1] == "FAIL"
assert station.score_job(job("Data Analyst", "London, United Kingdom"), {**F, "no_sponsorship": True})[1] == "FAIL"
assert station.score_job(job("Data Analyst", "Dublin, Ireland"), {**F, "salary_per_year": 35000, "currency": "EUR"})[1] == "FAIL"
assert station.score_job(job("Data Analyst", "Berlin, Germany", "Wir suchen und die der mit für " * 30), F)[1] == "FAIL"
assert station.score_job(job("Data Analyst", "Bengaluru, India"), {**F, "cv_match": 2})[1] in ("FAIL", "MARGINAL")

# --- the local model run, against a fake llama-server
ANS = {"Data Analyst": F, "Sales Executive": {**F, "archetype": "not_data", "cv_match": 1}}
class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        title = body["messages"][1]["content"].split("\n")[0][7:]
        out = {"choices": [{"message": {"content": json.dumps(ANS[title])}}]}
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(out).encode())
    def log_message(self, *a): pass
llm = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=llm.serve_forever, daemon=True).start()
os.environ["LLM_URL"] = f"http://127.0.0.1:{llm.server_port}/v1/chat/completions"
for jid, title in (("1", "Data Analyst"), ("2", "Sales Executive"), ("3", "Lead Data Scientist")):
    station.add_job(c, jid, "alert")
    c.execute("update jobs set title=?, company='Acme', location='Leeds, United Kingdom', jd='x', fetched_at=1 "
              "where id=?", (title, jid))
assert station.pre_evaluate(c) == "3 judged, 0 waiting"
st = {r[0]: (r[1], r[2]) for r in c.execute("select id, pre_verdict, co_status from jobs")}
assert st == {"1": ("PASS", "queued"), "2": ("FAIL", None), "3": ("FAIL", None)}, st
llm.shutdown(); llm.server_close()
station.add_job(c, "4", "alert"); c.execute("update jobs set title='Data Analyst', jd='x', fetched_at=1 where id='4'")
assert station.pre_evaluate(c) == "0 judged, 1 waiting"  # model down: nothing is guessed

# --- PC worker API and buttons, through the real HTTP handler
os.environ["WORKER_TOKEN"] = "t0ken"
srv = ThreadingHTTPServer(("127.0.0.1", 0), station.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
def call(path, data=None, token=None, origin=None, raw=None):
    h = {"Content-Type": "application/json" if raw is None else "application/octet-stream"}
    if token: h["Authorization"] = f"Bearer {token}"
    if origin: h["Origin"] = origin
    body = raw if raw is not None else json.dumps(data).encode() if data is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(base + path, body, h), timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
assert call("/api/work")[0] == 401 and call("/api/work", token="wrong")[0] == 401
work = json.loads(call("/api/work", token="t0ken")[1])
assert [j["id"] for j in work["score"]] == ["1"] and work["go"] == []
assert call("/api/score", {"id": "1", "verdict": "PASS", "score": 4.1, "reason": "fits"})[0] == 401
none = {"since": 0, "rows": [], "runs": []}
assert call("/api/usage", none)[0] == 401 and call("/api/usage", none, "t0ken")[0] == 200
assert call("/api/score", {"id": "1", "verdict": "PASS", "score": 4.1, "reason": "fits"}, "t0ken")[0] == 200
assert call("/act", {"id": "1", "a": "go"}, origin="http://evil.example")[0] == 403
offered = set(re.findall(r'(?:form|hold)\("(\w+)"', open(station.__file__, encoding="utf-8").read()))
assert {"go", "stop", "close"} <= offered and all(call("/act", {"id": "none", "a": a})[0] == 200 for a in offered), offered  # every button works
station.act(c, "2", "go")  # not scored by career-ops: no CV run
station.act(c, "1", "go")
assert [j["id"] for j in json.loads(call("/api/work", token="t0ken")[1])["go"]] == ["1"]
relay_before = station.meta(c, "li_relay_at")
assert [j["id"] for j in json.loads(call("/api/work?only=go", token="t0ken")[1])["go"]] == ["1"]
assert station.meta(c, "li_relay_at") == relay_before and call("/api/work?only=go")[0] == 401  # no side effects, still private
assert call("/api/file?name=../x.pdf", raw=b"%PDF", token="t0ken")[0] == 200  # basename only
assert os.path.exists(os.path.join(station.FILES, "x.pdf")) and not os.path.exists(os.path.join(tmp, "x.pdf"))
assert call("/api/file?name=evil.sh", raw=b"x", token="t0ken")[0] == 400
call("/api/go", {"id": "1", "status": "done", "files": ["cv-1.pdf", "x-cover.pdf"]}, "t0ken")
assert c.execute("select go_status, files from jobs where id='1'").fetchone()[1] == '["cv-1.pdf", "x-cover.pdf"]'
# a run the PC stops reporting on fails by itself; a slow one it still reports on doesn't, and a late finish counts
go_ = lambda: c.execute("select go_status from jobs where id='1'").fetchone()[0]
call("/api/go", {"id": "1", "status": "running", "step": 2}, "t0ken")
c.execute("update jobs set go_beat=1 where id='1'")
station.drop_dead_runs(c)
assert go_() == "running"  # this server has only just started
with um.patch.object(station, "STARTED", 0):
    call("/api/usage", {**none, "writing": "1"}, "t0ken")
    station.drop_dead_runs(c)
    assert go_() == "running"
    c.execute("update jobs set go_beat=? where id='1'", (station.now() - 601,))
    assert station.drop_dead_runs(c) == "1 cut off" and go_() == "error" and "cut off" in station.job_detail(c, "1")
    assert json.loads(call("/api/work?only=go", token="t0ken")[1])["go"] == []  # no retry by itself
call("/api/go", {"id": "1", "status": "done"}, "t0ken")
assert go_() == "done"
# Stop: the popup offers it, the PC hears it on its next question, and late reports can't undo it
put = lambda **d: json.loads(call("/api/go", {"id": "1", **d}, "t0ken")[1])
station.act(c, "1", "go")
assert "Cancel CV" in station.job_detail(c, "1") and put(status="running", step=2) == {} and put(status="alive") == {"stop": False}
assert "Stop CV run" in station.job_detail(c, "1") and call("/act", {"id": "1", "a": "stop"})[0] == 200
assert go_() == "stopped" and put(status="alive") == put(status="running", step=3) == put(status="done") == {"stop": True}
assert put(status="stopped", usd=.37) == {} and go_() == "stopped"
d_ = station.job_detail(c, "1")
assert "It had used $0.37" in d_ and "Create CV + cover letter" in d_ and "Stop CV run" not in d_
station.act(c, "1", "go")
assert put(status="alive") == {"stop": True} and put(status="stopped", usd=.1) == {} and go_() == "requested"  # the new request stays
station.act(c, "1", "close")
assert go_() == "stopped"  # closing a job ends its run too
station.act(c, "1", "reopen")
station.act(c, "1", "stop")
call("/api/go", {"id": "1", "status": "done"}, "t0ken")
assert go_() == "stopped"
c.execute("update jobs set go_status='done', go_note=null, go_usd=null where id='1'")
station.act(c, "2", "score")
assert c.execute("select co_status from jobs where id='2'").fetchone()[0] == "queued"
assert call("/logo/1")[0] == 404 and call("/files/x.pdf")[0] == 200
srv.shutdown(); srv.server_close()

# --- page: cards, charts once there is enough data, untrusted text escaped
c.execute("update jobs set company='<script>alert(1)</script>' where id='3'")
page = station.render(c, "/jobs")
assert "&lt;script&gt;" in page and "<script>alert" not in page
assert [station.bucket(r) for r in c.execute("select * from jobs order by id")] == ["green", "co", "red", "new"]
assert 'data-b=green' in page and "Charts appear after" in page and "Awaiting analysis" in page
d1, d2, d4 = (station.job_detail(c, i) for i in ("1", "2", "4"))
assert "CV ready" in d1 and "/files/x-cover.pdf" in d1 and "fits" in d1 and "next scoring run" in d1
assert "Regenerate CV + cover letter" in d1 and "Create CV + cover letter" not in d1
assert 'data-hold><input type=hidden name=id value="1"><button name=a value=go class="hold"' in d1  # costs usage: hold to confirm
assert "role=menu hidden" in d1 and "class=dtabs role=tablist" in d1 and 'data-t=app' in d1
station.act(c, "1", "go")  # regenerate: back in the PC queue, then the worker reports done again
assert c.execute("select go_status from jobs where id='1'").fetchone()[0] == "requested"
c.execute("update jobs set go_status='done' where id='1'")
assert "Together that makes" in d1 and "queued for career-ops" in d2 and "Send to career-ops anyway" not in d2
assert "Waiting for analysis" in d4 and station.job_detail(c, "nope") is None
assert "career-ops couldn't" not in d1 and "&lt;script&gt;" in station.job_detail(c, "3")
assert "senior roles" in station.job_detail(c, "3")
c.execute("update jobs set co_why='Strong fit. Leeds.' where id='1'")
assert "Strong fit. Leeds." in station.job_detail(c, "1")
# closing a job: its own bucket, out of every queue, reversible
assert "Close job" in station.job_detail(c, "2") and "Reopen job" not in station.job_detail(c, "2")
station.act(c, "2", "close")
assert station.bucket(c.execute("select * from jobs where id='2'").fetchone()) == "closed"
assert "Reopen job" in station.job_detail(c, "2") and "Close job" not in station.job_detail(c, "2")
assert "2" not in [j["id"] for j in station.work_for_pc(c)["score"]] and 'data-b=closed' in station.render(c, "/jobs")
assert "phone" not in station.render(c, "/jobs").lower() and "phone" not in station.job_detail(c, "1").lower()
station.act(c, "2", "reopen")
assert station.bucket(c.execute("select * from jobs where id='2'").fetchone()) == "co"
# re-judging keeps career-ops' result; only unscored passes are queued
os.environ["LLM_URL"] = "http://127.0.0.1:9/none"
for i in range(40):
    station.add_job(c, f"t{i}", "a")
c.execute("update jobs set fetched_at=1, title='Data Analyst', location='London, United Kingdom', company='Co' where id like 't%'")
page = station.render(c, "/jobs")
assert "New jobs per day" in page and "By country" in page and "By city" in page and "<svg" in page
assert "4 judged" not in station.digest_text(c) and "new jobs in the last day" in station.digest_text(c)
# --- locations and missing tools
for loc, want in (("Greater Hyderabad Area", ("Hyderabad", "India")), ("Warsaw Metropolitan Area", ("Warsaw", "Poland")),
                  ("Mumbai Metropolitan Region", ("Mumbai", "India")), ("England, United Kingdom", ("Anywhere in United Kingdom", "United Kingdom")),
                  ("Gurgaon, Haryana, India", ("Gurugram", "India")), ("Belfast, Northern Ireland, United Kingdom", ("Belfast", "United Kingdom")),
                  ("Katowice, Śląskie, Poland", ("Katowice", "Poland")), ("Pune Division, Maharashtra, India", ("Pune", "India"))):
    assert (station.city(loc), station.country(loc)) == want, (loc, station.city(loc), station.country(loc))
assert station.missing_tools({"missing_tools": ["Spark", "MSc in Data Science", "visa sponsorship", "dbt", "remote work"]}) == ["Spark", "dbt"]
assert station.missing_tools({"gaps": "Tableau, 2 years software engineering"}) == ["Tableau"]
# --- tabs and the live server page
assert "Show full charts" in station.render(c, "/jobs") and "/api/stats" in station.render(c, "/server")
station.meta(c, "last_collect", {"alerts": "a@x: 3 new jobs; b@x: error: bad", "linkedin": "9 read", "pre-eval": "2 judged", "at": station.now()})
page = station.render(c, "/jobs")
assert 'href="/server" class=on' in station.render(c, "/server") and "3 new from alerts" in page and 'class="chip bad"' in page
import monitor
c.execute("delete from llm_calls")
c.execute("insert into llm_calls values(?,?,?,?,?,?,?,?,?)", (station.now(), 1, 2000, 1000, 1500.0, 50, 400.0, None, "t"))
c.execute("insert into llm_calls values(?,?,?,?,?,?,?,?,?)", (station.now(), 0, 300000, None, None, None, None, "timeout", "t"))
st = monitor.llm_stats(c)
assert st["calls"] == 2 and st["failed"] == 1 and st["timeouts"] == 1 and st["p50"] == 2000 and st["prompt_tps"] == 666.7
# --- token tracker: transcripts counted once per call, sorted into workflow and chats, stored without double counting
import usage
root = os.path.join(tmp, "transcripts")
iso = lambda ago: datetime.utcfromtimestamp(time.time() - ago).isoformat() + "Z"
def said(i, model, ago, **u):
    return json.dumps({"type": "assistant", "timestamp": iso(ago), "message": {"id": i, "model": model, "usage": u}}) + "\n"
for folder in ("career", "mine"):
    os.makedirs(os.path.join(root, folder))
run_ = os.path.join(root, "career", "run1.jsonl")
with open(run_, "w", encoding="utf-8") as f:
    f.write(json.dumps({"type": "user", "timestamp": iso(60), "message": {"content": "Write the cover letter\nRole: ML Engineer\nCompany: Acme\n"}}) + "\n")
    f.write(said("a", "claude-sonnet-5-5", 40, input_tokens=1000, output_tokens=2000, cache_read_input_tokens=10_000,
                 cache_creation_input_tokens=5000, cache_creation={"ephemeral_1h_input_tokens": 5000}))
    f.write(said("a", "claude-sonnet-5-5", 40, input_tokens=1000, output_tokens=2000, cache_read_input_tokens=10_000,
                 cache_creation_input_tokens=5000, cache_creation={"ephemeral_1h_input_tokens": 5000}))  # one call, two lines
    f.write(said("s", "<synthetic>", 39, input_tokens=0, output_tokens=0))
with open(os.path.join(root, "mine", "chat.jsonl"), "w", encoding="utf-8") as f:
    f.write(said("b", "claude-opus-5-5", 30, input_tokens=100, output_tokens=100))
mt_ = usage.Meter(root, "career")
hr = time.time() - 3600
assert mt_.spent(hr) == 0.002 + 0.02 + 0.001 + 0.02 and mt_.spent(hr, scoring=True) == 0, mt_.spent(hr)
assert mt_.spent(time.time() - 5) == 0  # a run only pays for calls made since it started
with open(run_, "a", encoding="utf-8") as f:
    f.write(said("c", "claude-sonnet-5-5", 10, input_tokens=0, output_tokens=1000)[:-9])  # still being written
mt_.spent(hr)
assert len(mt_.calls) == 2
try:
    usage.Meter(root, "gone").spent(0)
    raise AssertionError("a missing transcript folder must not read as nothing spent")
except OSError:
    pass
rep = json.loads(json.dumps({**mt_.report(time.time() - 3600), "off": True}))
assert rep["runs"][0][4:7] == ["Cover letter", "ML Engineer at Acme", 1], rep["runs"]
station.save_usage(c, rep); station.save_usage(c, rep)  # sent twice, counted once
tk = monitor.token_stats(c)
assert monitor.task_kind("Pre-evaluating Data Analyst at Acme") == "Pre-evaluating jobs" and monitor.task_kind("Reading skills for X at Y") == "Reading skills"
assert tk["claude"]["workflow"]["5h"]["total"] == 18_000 and tk["claude"]["chats"]["24h"]["total"] == 200
assert tk["gemma"]["24h"] == {"calls": 2, "failed": 1, "read": 1000, "written": 50, "ms": 302000}
assert sum(h[0] for h in tk["claude"]["hourly"]) == 18_000 and sum(h[0] for h in tk["gemma"]["hourly"]) == 1000
assert tk["claude"]["tasks"][0]["runs"] == 1 and station.meta(c, "claude_seen")["off"] is True
snap = json.loads(json.dumps(monitor.snapshot(c)))
assert snap["now"] is None and snap["llm"]["gen_tps"] == 125.0
assert monitor.pct([1, 2, 3, 4, 100], 99) == 100 and monitor.pct([], 50) is None
# --- applied roles: marked time kept, replies sorted by the model, rounds counted, ghosting after 30 days
class FakeReply(BaseHTTPRequestHandler):
    def do_POST(self):
        t = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"][1]["content"].lower()
        kind = ("rejection" if "unfortunately" in t else "interview" if "interview" in t else
                "acknowledgement" if "received" in t else "unrelated")
        ans = {"kind": kind, "round": 2 if "second round" in t else 0}
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(ans)}}]}).encode())
    def log_message(self, *a): pass
fr = ThreadingHTTPServer(("127.0.0.1", 0), FakeReply)
threading.Thread(target=fr.serve_forever, daemon=True).start()
os.environ["LLM_URL"] = f"http://127.0.0.1:{fr.server_port}/v1/chat/completions"
os.environ.pop("GMAIL_ACCOUNTS", None)
assert 'value=applied class=sw role=switch aria-checked=false' in station.job_detail(c, "1") and station.collect_replies(c) == "no applications to watch"
station.act(c, "1", "applied")
j1 = c.execute("select * from jobs where id='1'").fetchone()
assert station.bucket(j1) == "applied" and abs(j1["applied_at"] - station.now()) < 5
assert 'value=unapply class=sw role=switch aria-checked=true' in station.job_detail(c, "1") and "Close job" not in station.job_detail(c, "1")
assert "Waiting to hear back" in station.job_detail(c, "1") and "data-b=applied" in station.render(c, "/jobs")
def note(i, text, app="com.linkedin.android", ago=0):
    c.execute("insert into notifications(id, app, title, text, at) values(?,?,?,?,?)", (i, app, "Acme", text, station.now() - ago))
note(9001, "Acme: your application was received")
note(9002, "Acme invites you to an interview")
note(9003, "Acme: interview, second round next week")
note(9004, "Acme is hiring 30 analysts")  # an alert: unrelated
note(9005, "Acme: unfortunately we won't proceed", app="com.google.android.gm")  # Gmail's own: read via IMAP instead
assert station.collect_replies(c).endswith("3 new replies")
j1 = c.execute("select * from jobs where id='1'").fetchone()
assert (j1["outcome"], j1["rounds"]) == ("interviewing", 2) and station.app_status(j1) == "Interviewing: 2 interview rounds so far"
assert station.collect_replies(c).endswith("0 new replies")  # each message is sorted once
note(9006, "Acme: unfortunately we have chosen another candidate")
station.collect_replies(c)
j1 = c.execute("select * from jobs where id='1'").fetchone()
assert j1["outcome"] == "rejected" and station.app_status(j1).endswith("after 2 interview rounds")
assert "unfortunately" in station.job_detail(c, "1") or "rejection" in station.job_detail(c, "1")
assert station.bucket(j1) == "rejected" and "data-b=rejected" in station.render(c, "/jobs")  # its own bucket
assert c.execute("select subject from replies where id='n9004|1'").fetchone()[0] == "(filtered)"  # junk: no model call
# which company a message belongs to: the sender or subject decides; a body naming several applied firms is a digest
JL = [{"company": "Acme Ltd"}, {"company": "Amazon"}, {"company": "ASOS.com"}]
assert station.owner_ok({"company": "Amazon"}, JL, "Amazon Jobs <no-reply@amazon.com> Amazon application: Status update", "")
assert not station.owner_ok({"company": "Acme Ltd"}, JL, "Amazon Jobs Amazon application: Status update", "Acme")
assert station.owner_ok({"company": "ASOS.com"}, JL, "LinkedIn Alex, your application was sent to ASOS.com", "")
assert not station.owner_ok({"company": "Acme Ltd"}, JL, "LinkedIn Your weekly update", "roles at Acme and Amazon")
assert station.owner_ok({"company": "Acme Ltd"}, JL, "LinkedIn Your application was viewed", "Acme viewed your application")
for junk in ("LinkedIn Alex, apply now to 'Data Scientist II - Zonda at CoStar'", "Your Amazon A to Z verification code",
             "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com> 30 new jobs", "Acme is hiring 30 analysts"):
    assert station.JUNK.search(junk) or station.JUNK_FROM.search(junk), junk
for real in ("Amazon application: Status update", "Thank you for applying to ASOS", "Interview invitation: Acme",
             "Assessment event for the Graduate role", "Are you still interested in the Data Analyst role?"):
    assert not station.JUNK.search(real), real
# HTML-only mail is read as text, so a rejection in the body is seen
from email.message import EmailMessage
em = EmailMessage(); em["Subject"] = "Status update"
em.set_content("<html><style>p{x:1}</style><p>Thank you.</p><p>Unfortunately we will not move forward &amp; wish you well.</p></html>", subtype="html")
pb = station.plain_body(em)
assert "Unfortunately we will not move forward & wish you well." in pb and "x:1" not in pb and "<p>" not in pb, pb
# ghosting: 30+ days with only an acknowledgement; a later reply would turn it back
c.execute("update jobs set applied_at=?, company='Globex' where id='4'", (station.now() - 40 * station.DAY,))
station.update_outcome(c, c.execute("select * from jobs where id='4'").fetchone())
j4 = c.execute("select * from jobs where id='4'").fetchone()
assert j4["outcome"] == "ghosted" and station.app_status(j4) == "No response for 30+ days"
station.act(c, "1", "unapply")
assert c.execute("select applied_at, outcome from jobs where id='1'").fetchone()[:] == (None, None)
assert not c.execute("select 1 from replies where job_id='1'").fetchone()
# --- Gmail: IMAP and API mailboxes, sign-in, refresh
import mail_source
saved_env = {k: os.environ.get(k) for k in ("GMAIL_AUTH", "GMAIL_ACCOUNTS", "GMAIL_USER", "GMAIL_APP_PASSWORD", "GOOGLE_CLIENT_FILE")}
for k in saved_env:
    os.environ.pop(k, None)
THREAD = 1789012345678901234  # one Gmail thread: X-GM-THRID over IMAP, the same number in hex over the API
APPLIED = int(datetime(2026, 11, 2, 12).timestamp())  # noon, so the date is 2026/11/02 in any time zone
def mail(mid, sender, subject, body, company=None):
    head = f"Message-ID: <{mid}>\r\n" if mid else ""
    return {"mid": mid, "company": company, "head": f"{head}\r\n".encode(), "raw": (f"{head}From: {sender}\r\nSubject: {subject}\r\n"
            f"Date: Tue, 03 Nov 2026 09:00:00 +0000\r\n\r\n{body}\r\n").encode()}
LI = "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>"
MAIL = [mail("alert1@li", LI, "Data Analyst: new job", "https://www.linkedin.com/comm/jobs/view/5000000001/"),
        mail("alert2@li", LI, "Data Analyst: new job", "https://www.linkedin.com/comm/jobs/view/5000000002/"),
        mail(None, LI, "Data Analyst: new job", "https://www.linkedin.com/comm/jobs/view/5000000003/"),  # no Message-ID
        mail("reply1@initech", "Initech Careers <careers@initech.example>", "Interview invitation: Initech",
             "We would like to invite you to an interview.", "Initech")]
def wanted(query):  # what Gmail would find: the alerts, or the mail naming an applied company
    alerts = "jobalerts-noreply@linkedin.com OR" in query
    return [i for i, m in enumerate(MAIL) if (m["company"] is None) == alerts and (alerts or m["company"] in query)]
class FakeImap:
    searches, bodies, logouts = [], [], []
    def __init__(self, host): assert host == "imap.gmail.com"
    def login(self, user, pw):
        if pw == "wrong": raise mail_source.imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
    def select(self, box, readonly=False): assert (box, readonly) == ("INBOX", True)  # read-only: nothing marked read
    def search(self, charset, *args):
        FakeImap.searches.append(args)
        return "OK", [" ".join(str(i + 1) for i in wanted(args[1])).encode()]
    def fetch(self, num, what):
        m = MAIL[int(num) - 1]
        if what == "(BODY.PEEK[])":
            FakeImap.bodies.append(m["mid"])
            return "OK", [(f"{int(num)} (BODY[] {{{len(m['raw'])}}}".encode(), m["raw"]), b")"]
        head = m["head"]
        thrid = f"X-GM-THRID {THREAD} " if "X-GM-THRID" in what else ""
        return "OK", [(f"{int(num)} ({thrid}BODY[HEADER.FIELDS (MESSAGE-ID)] {{{len(head)}}}".encode(), head), b")"]
    def logout(self): FakeImap.logouts.append(1)
with um.patch.object(station, "DB", os.path.join(tmp, "gmail.db")):
    gc = station.db()
assert station.collect_alerts(gc) == "skipped: set GMAIL_ACCOUNTS"  # imap is the default; no accounts, no mail read
os.environ["GMAIL_ACCOUNTS"] = "a@example.com:app pw"
with um.patch.object(mail_source.imaplib, "IMAP4_SSL", FakeImap):
    # IMAP alerts: today's X-GM-RAW string, jobs added, mails rows written
    assert station.collect_alerts(gc) == "a@example.com: 3 new jobs" and len(FakeImap.logouts) == 1
    assert FakeImap.searches[-1] == ("X-GM-RAW", '"from:(jobalerts-noreply@linkedin.com OR jobs-noreply@linkedin.com) newer_than:14d"')
    assert {r[0] for r in gc.execute("select id from jobs")} == {"5000000001", "5000000002", "5000000003"}
    assert {r[0] for r in gc.execute("select id from mails")} == {"<alert1@li>", "<alert2@li>", "a@example.com:3"}  # no header: address and key
    # IMAP alerts: a second run adds nothing and downloads no body
    FakeImap.bodies.clear()
    assert station.collect_alerts(gc) == "a@example.com: 0 new jobs" and FakeImap.bodies == []
    # IMAP replies: today's escaping, the reply classified, its thread taken from X-GM-THRID
    gc.execute("insert into jobs(id, title, company, applied_at) values('g1', 'Analyst', 'Initech', ?)", (APPLIED,))
    assert station.collect_replies(gc) == "1 new replies"
    assert FakeImap.searches[-1] == ("X-GM-RAW", '"\\"Initech\\" after:2026/11/02 -from:jobalerts-noreply@linkedin.com"')
    assert tuple(gc.execute("select id, kind, thread, source from replies").fetchone()) == \
        ("<reply1@initech>|g1", "interview", str(THREAD), "email")
    FakeImap.bodies.clear()
    assert station.collect_replies(gc) == "0 new replies" and FakeImap.bodies == []  # seen reply: no body downloaded
    # two accounts, one refused: the other's jobs still arrive and the status line names the failing account
    gc.execute("delete from mails"); gc.execute("delete from jobs where id like '5%'")
    os.environ["GMAIL_ACCOUNTS"] = "bad@example.com:wrong,a@example.com:app pw"
    got = station.collect_alerts(gc)
    assert got == "bad@example.com: error: error: [AUTHENTICATIONFAILED] Invalid credentials; a@example.com: 3 new jobs", got
    assert station.collect_replies(gc) == "bad@example.com: error: error: [AUTHENTICATIONFAILED] Invalid credentials; 0 new replies"
    with mail_source.ImapMailbox("a@example.com", "app pw") as box:  # IMAP quoting escapes backslashes and quotes
        box.search('x\\y "z"')
    assert FakeImap.searches[-1] == ("X-GM-RAW", '"x\\\\y \\"z\\""')
    rows = {r["name"]: r for r in station.mail_status(gc)}  # each mailbox's last read, for the Server page
    assert rows["bad@example.com"]["err"] == "error: [AUTHENTICATIONFAILED] Invalid credentials" and not rows["bad@example.com"].get("ok_at")
    assert rows["a@example.com"]["err"] is None and rows["a@example.com"]["ok_at"] >= rows["a@example.com"]["at"] - 1
    assert not [p for p in station.brief_facts(gc)["problems"] if "example.com" in p]  # IMAP errors never reach the brief
# GMAIL_AUTH and GOOGLE_CLIENT_FILE: empty means the default; a bad value says how to fix it
os.environ.pop("GMAIL_ACCOUNTS")
os.environ["GMAIL_AUTH"] = ""
assert station.collect_alerts(gc) == "skipped: set GMAIL_ACCOUNTS"
os.environ["GMAIL_AUTH"] = "pop3"
try:
    station.collect_alerts(gc)
    assert False, "a bad GMAIL_AUTH must not be read as imap"
except ValueError as e:
    assert str(e) == "GMAIL_AUTH must be imap or oauth, not 'pop3'; fix it in .env"
assert station.google_client_file() == os.path.join(station.HOME, "google_client.json")
os.environ["GOOGLE_CLIENT_FILE"] = ""
assert station.google_client_file() == os.path.join(station.HOME, "google_client.json")
os.environ["GOOGLE_CLIENT_FILE"] = os.path.join("keys", "c.json")  # relative: next to station.py
assert station.google_client_file() == os.path.join(station.HOME, "keys", "c.json")
# a fake Google: the Gmail API under /gmail/v1/users/me and the token endpoint under /token
import base64, contextlib, hashlib, io, socket, sys
saved_read_seconds, mail_source.REDIRECT_READ_SECONDS = mail_source.REDIRECT_READ_SECONDS, 0.5  # drop the fake browsers' silent connections quickly
class FakeGoogle(BaseHTTPRequestHandler):
    calls, access, refuse, forbid, no_refresh, consent, refreshed, pages = [], "none", 0, False, False, {}, 0, []
    def reply(self, code, data):
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(data).encode())
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        FakeGoogle.calls.append(("GET", u.path, q))
        if self.headers.get("Authorization") != f"Bearer {FakeGoogle.access}":
            return self.reply(401, {"error": {"code": 401, "message": "Invalid Credentials"}})
        if FakeGoogle.forbid:
            return self.reply(403, {"error": {"code": 403, "message": "Gmail API has not been used in project 1 before"}})
        path = u.path[len("/gmail/v1/users/me/"):]
        if path == "profile":
            return self.reply(200, {"emailAddress": "a@example.com"})
        if path == "messages":  # the first match on page one, the rest behind a nextPageToken
            ids = [f"m{i}" for i in wanted(q["q"])]
            page = ids[1:] if q.get("pageToken") == "p2" else ids[:1]
            more = {"nextPageToken": "p2"} if len(ids) > 1 and "pageToken" not in q else {}
            return self.reply(200, {**({"messages": [{"id": i} for i in page]} if page else {}), **more})
        m = MAIL[int(path.split("/")[1][1:])]
        if q.get("format") == "raw":
            return self.reply(200, {"raw": base64.urlsafe_b64encode(m["raw"]).decode().rstrip("=")})
        head = [{"name": "Message-Id", "value": f"<{m['mid']}>"}] if m["mid"] else []
        return self.reply(200, {"threadId": format(THREAD, "x"), "payload": {"headers": head}})
    def do_POST(self):
        form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        FakeGoogle.calls.append(("POST", self.path, form))
        assert self.path == "/token" and (form["client_id"], form["client_secret"]) == ("cid", "csecret")
        if FakeGoogle.refuse:
            return self.reply(FakeGoogle.refuse, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
        if form["grant_type"] == "authorization_code":  # PKCE: the verifier must hash to the challenge sent to consent
            s256 = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if (form["code"], s256, form["redirect_uri"]) != ("code-1", FakeGoogle.consent["code_challenge"], FakeGoogle.consent["redirect_uri"]):
                return self.reply(400, {"error": "invalid_grant"})
            FakeGoogle.access = "access-1"
            return self.reply(200, {"access_token": "access-1", "expires_in": 3599, **({} if FakeGoogle.no_refresh else {"refresh_token": "refresh-1"})})
        assert (form["grant_type"], form["refresh_token"]) == ("refresh_token", "refresh-1")
        FakeGoogle.refreshed += 1
        FakeGoogle.access = f"refreshed-{FakeGoogle.refreshed}"  # each refresh makes the previous access token stale
        return self.reply(200, {"access_token": FakeGoogle.access, "expires_in": 3599})
    def log_message(self, *a): pass
fgo = ThreadingHTTPServer(("127.0.0.1", 0), FakeGoogle)
threading.Thread(target=fgo.serve_forever, daemon=True).start()
gbase = f"http://127.0.0.1:{fgo.server_port}"
saved_api, saved_tokens = mail_source.GMAIL_API, station.GMAIL_TOKENS
mail_source.GMAIL_API = f"{gbase}/gmail/v1/users/me"
gdir = tempfile.mkdtemp()
station.GMAIL_TOKENS = tokdir = os.path.join(gdir, "gmail_tokens")
client_path = os.path.join(gdir, "client.json")
json.dump({"installed": {"client_id": "cid", "client_secret": "csecret", "auth_uri": "https://accounts.example/auth",
                         "token_uri": f"{gbase}/token", "redirect_uris": ["http://localhost"]}}, open(client_path, "w"))
os.environ["GOOGLE_CLIENT_FILE"] = client_path
tok_path = os.path.join(tokdir, "a@example.com.json")
os.makedirs(tokdir, mode=0o755)  # already there, too open: saving a sign-in closes it to 0o700
def browser(answer=lambda q: f"code=code-1&state={q['state']}"):
    """Stands in for webbrowser.open: Google's consent, then the redirect back to Station's loopback address."""
    def open_url(url):
        FakeGoogle.consent = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        back = FakeGoogle.consent["redirect_uri"]
        def visit():
            silent = socket.create_connection(("127.0.0.1", urllib.parse.urlsplit(back).port))  # connects, sends nothing
            urllib.request.urlopen(back + "favicon.ico", timeout=10).read()  # browsers ask for this too
            FakeGoogle.pages.append(urllib.request.urlopen(f"{back}?{answer(FakeGoogle.consent)}", timeout=10).read().decode())
            silent.close()
        FakeGoogle.visit = threading.Thread(target=visit, daemon=True)
        FakeGoogle.visit.start()
        return True
    return open_url
def last_page():  # what the browser tab showed after the redirect
    FakeGoogle.visit.join(10)
    return FakeGoogle.pages[-1]
def refused(run):
    try:
        run()
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    assert False, "expected an error"
# oauth with no saved sign-in: the collector says how to sign in
os.environ["GMAIL_AUTH"] = "oauth"
assert station.collect_alerts(gc) == "skipped: run python station.py gmail-login"
# login: consent URL read-only with PKCE, verified by the token endpoint; token saved; address printed
out = io.StringIO()
with um.patch.object(mail_source.webbrowser, "open", browser()), um.patch.object(station, "load_env", lambda: None), \
        um.patch.object(sys, "argv", ["station.py", "gmail-login"]), contextlib.redirect_stdout(out):
    station.main()
assert out.getvalue().splitlines()[-1] == "signed in as a@example.com", out.getvalue()
assert last_page() == "Station: signed in. You can close this tab."
assert "https://accounts.example/auth?" in out.getvalue()  # the link is printed too, for phones where no browser opens
assert FakeGoogle.consent["scope"] == "https://www.googleapis.com/auth/gmail.readonly"
assert {k: FakeGoogle.consent[k] for k in ("response_type", "code_challenge_method", "access_type", "prompt", "client_id")} == \
    {"response_type": "code", "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent", "client_id": "cid"}
assert re.fullmatch(r"http://127\.0\.0\.1:\d+/", FakeGoogle.consent["redirect_uri"]) and len(FakeGoogle.consent["state"]) >= 20
saved = json.load(open(tok_path))
assert set(saved) == {"address", "refresh_token", "access_token", "expires_at"} and saved["refresh_token"] == "refresh-1"
assert "cid" not in json.dumps(saved) and "csecret" not in json.dumps(saved)  # the client stays in its own file
assert os.listdir(tokdir) == ["a@example.com.json"]  # written atomically: no temp file left behind
if os.name == "posix":  # Windows only honours the read-only bit
    assert os.stat(tok_path).st_mode & 0o777 == 0o600 and os.stat(tokdir).st_mode & 0o777 == 0o700
first_state = FakeGoogle.consent["state"]
# login fails, and saves nothing, on a wrong state, a refused consent, no refresh token, or a Gmail API error
os.remove(tok_path)
with um.patch.object(mail_source.webbrowser, "open", browser(lambda q: "code=code-1&state=forged")), contextlib.redirect_stdout(io.StringIO()):
    assert "did not match this login" in refused(lambda: mail_source.login(client_path, tokdir))
assert "did not work" in last_page() and "close this tab" not in FakeGoogle.pages[-1]
assert FakeGoogle.consent["state"] != first_state  # a new random state for each login
with um.patch.object(mail_source.webbrowser, "open", browser(lambda q: f"error=access_denied&state={q['state']}")), contextlib.redirect_stdout(io.StringIO()):
    assert "Google refused the sign-in (access_denied)" in refused(lambda: mail_source.login(client_path, tokdir))
assert "did not work" in last_page()
with um.patch.object(mail_source.webbrowser, "open", browser(lambda q: f"state={q['state']}")), contextlib.redirect_stdout(io.StringIO()):
    assert refused(lambda: mail_source.login(client_path, tokdir)) == \
        "RuntimeError: Google's reply had no sign-in code: run python station.py gmail-login again"
with um.patch.object(mail_source.webbrowser, "open", browser()), um.patch.object(FakeGoogle, "no_refresh", True), contextlib.redirect_stdout(io.StringIO()):
    assert "sent no refresh token" in refused(lambda: mail_source.login(client_path, tokdir))
with um.patch.object(mail_source.webbrowser, "open", browser()), um.patch.object(FakeGoogle, "forbid", True), contextlib.redirect_stdout(io.StringIO()):
    assert "Gmail API 403: Gmail API has not been used in project 1" in refused(lambda: mail_source.login(client_path, tokdir))
with um.patch.object(mail_source.webbrowser, "open", browser()), um.patch.object(FakeGoogle, "refuse", 400), \
        contextlib.redirect_stdout(io.StringIO()):  # Google's own reason, and the fix
    assert refused(lambda: mail_source.login(client_path, tokdir)) == "RuntimeError: Google refused the sign-in code " \
        f"(invalid_grant: Token has been expired or revoked.): check {client_path} is the Desktop app client, " \
        "then run python station.py gmail-login again"
assert mail_source._token_error(urllib.error.HTTPError("u", 502, "Bad Gateway", {}, io.BytesIO(b"<html>"))) == "HTTP 502"
assert not os.path.exists(tok_path)
with um.patch.object(station, "load_env", lambda: None), um.patch.object(sys, "argv", ["station.py", "gmail-login"]), \
        um.patch.dict(os.environ, {"GOOGLE_CLIENT_FILE": os.path.join(gdir, "nope.json")}):
    try:  # the command line ends with the message alone, no traceback
        station.main()
        assert False, "gmail-login without a client file must fail"
    except SystemExit as e:
        assert str(e.code).startswith("No OAuth client at ") and "Traceback" not in str(e.code)
assert refused(lambda: mail_source._wait_for_code("s", lambda uri: None, timeout=1)).startswith("RuntimeError: No sign-in came back")
missing, web = os.path.join(gdir, "nope.json"), os.path.join(gdir, "web.json")
json.dump({"web": {"client_id": "cid"}}, open(web, "w"))
no_client = lambda p: f"RuntimeError: No OAuth client at {p}: download the " \
    "Desktop app client JSON (README, Gmail without an app password) or set GOOGLE_CLIENT_FILE"
assert refused(lambda: mail_source.login(missing, tokdir)) == no_client(missing)
for i, bad in enumerate(("not json", "[]", "{}", '{"installed": {"client_id": "cid"}}')):  # unreadable or incomplete
    open(os.path.join(gdir, f"bad{i}.json"), "w").write(bad)
    assert refused(lambda: mail_source.login(os.path.join(gdir, f"bad{i}.json"), tokdir)) == no_client(os.path.join(gdir, f"bad{i}.json"))
assert refused(lambda: mail_source.login(web, tokdir)) == f"RuntimeError: {web} is not a Desktop app client: create one of type Desktop app"
with um.patch.object(mail_source.webbrowser, "open", browser()), contextlib.redirect_stdout(io.StringIO()):
    assert mail_source.login(client_path, tokdir) == "a@example.com"
open(os.path.join(tokdir, "notes.txt"), "w").close()  # only saved sign-ins count as accounts
assert [a for a, _ in station.mailboxes()] == ["a@example.com"]
# Gmail API: the same alerts as over IMAP, from both result pages; a second run downloads no bodies
imap_thread = gc.execute("select thread from replies where job_id='g1'").fetchone()[0]
gc.execute("delete from mails"); gc.execute("delete from replies"); gc.execute("delete from jobs where id like '5%'")
raw_gets = lambda: [p for m, p, q in FakeGoogle.calls if q.get("format") == "raw"]
assert station.collect_alerts(gc) == "a@example.com: 3 new jobs"
assert {r[0] for r in gc.execute("select id from jobs where id like '5%'")} == {"5000000001", "5000000002", "5000000003"}
assert {r[0] for r in gc.execute("select id from mails")} == {"<alert1@li>", "<alert2@li>", "a@example.com:m2"}
assert any(q.get("pageToken") == "p2" for m, p, q in FakeGoogle.calls)
FakeGoogle.calls.clear()
assert station.collect_alerts(gc) == "a@example.com: 0 new jobs" and raw_gets() == []
# Gmail API replies: the plain Gmail query, the reply sorted, its thread stored in decimal like IMAP's
assert station.collect_replies(gc) == "1 new replies"
assert [q["q"] for m, p, q in FakeGoogle.calls if p.endswith("/messages")][-1] == '"Initech" after:2026/11/02 -from:jobalerts-noreply@linkedin.com'
assert tuple(gc.execute("select kind, thread from replies where job_id='g1'").fetchone()) == ("interview", imap_thread)
FakeGoogle.calls.clear()
assert station.collect_replies(gc) == "0 new replies" and raw_gets() == []
# an expired access token is refreshed and saved; a 401 before expiry refreshes once and retries
saved = json.load(open(tok_path))
json.dump({**saved, "expires_at": 0}, open(tok_path, "w"))
FakeGoogle.calls.clear()
assert station.collect_alerts(gc) == "a@example.com: 0 new jobs"
refreshes = lambda: [f for m, p, f in FakeGoogle.calls if m == "POST"]
assert [f["grant_type"] for f in refreshes()] == ["refresh_token"]
now_saved = json.load(open(tok_path))
assert now_saved["access_token"] == FakeGoogle.access != saved["access_token"] and now_saved["expires_at"] > time.time() + 3000
assert now_saved["refresh_token"] == "refresh-1"
FakeGoogle.access, FakeGoogle.calls[:] = "revoked-elsewhere", []
assert station.collect_alerts(gc) == "a@example.com: 0 new jobs" and len(refreshes()) == 1
assert json.load(open(tok_path))["access_token"] == FakeGoogle.access
last_ok = {r["name"]: r for r in station.mail_status(gc)}["a@example.com"]["ok_at"]
assert last_ok
# other API errors carry Google's message so the fix is visible
with um.patch.object(FakeGoogle, "forbid", True):
    assert station.collect_alerts(gc) == "a@example.com: error: RuntimeError: Gmail API 403: Gmail API has not been used in project 1 before"
# a token endpoint that is down is not a lapsed sign-in
FakeGoogle.access = "stale"
with um.patch.object(FakeGoogle, "refuse", 500):
    assert station.collect_alerts(gc).startswith("a@example.com: error: HTTPError: HTTP Error 500")
# a revoked sign-in (400 invalid_grant, or 401): the status line, the Server page and the brief say sign in again
SIGN = "a@example.com: error: SignInNeeded: sign in again: python station.py gmail-login"
with um.patch.object(FakeGoogle, "refuse", 401):
    assert station.collect_alerts(gc) == SIGN
FakeGoogle.refuse = 400
assert station.collect_alerts(gc) == SIGN and station.collect_replies(gc) == SIGN + "; 0 new replies"
row = {r["name"]: r for r in station.mail_status(gc)}["a@example.com"]
assert row["err"] == "SignInNeeded: sign in again: python station.py gmail-login" and row["ok_at"] == last_ok  # last success kept
assert "Gmail a@example.com: sign in again: python station.py gmail-login" in station.brief_facts(gc)["problems"]
with um.patch.object(station, "DB", os.path.join(tmp, "gmail.db")):
    gsrv = ThreadingHTTPServer(("127.0.0.1", 0), station.Handler)
    threading.Thread(target=gsrv.serve_forever, daemon=True).start()
    stats = urllib.request.urlopen(f"http://127.0.0.1:{gsrv.server_port}/api/stats", timeout=10).read().decode()
    gsrv.shutdown(); gsrv.server_close()
assert [s["err"] for s in json.loads(stats)["sources"] if s["name"] == "a@example.com"] == [row["err"]]
assert "Traceback" not in stats + SIGN + json.dumps(station.brief_facts(gc))
FakeGoogle.refuse = 0
# a deleted sign-in leaves no stale row on the Server page and no "sign in again" in the brief
os.rename(tok_path, tok_path + ".bak")
assert station.mail_status(gc) == [] and not [p for p in station.brief_facts(gc)["problems"] if "a@example.com" in p]
os.rename(tok_path + ".bak", tok_path)
with um.patch.dict(os.environ, {"GMAIL_AUTH": "pop3"}):
    assert station.mail_status(gc) == []  # a bad GMAIL_AUTH hides the rows instead of breaking the Server page
# Station only ever reads: GETs on profile, messages and messages/<id>
FakeGoogle.calls.clear()
station.collect_alerts(gc); station.collect_replies(gc)
with um.patch.object(mail_source.webbrowser, "open", browser()), contextlib.redirect_stdout(io.StringIO()):
    mail_source.login(client_path, tokdir)
api = {(m, re.sub(r"/m\d+$", "/<id>", p)) for m, p, q in FakeGoogle.calls if p.startswith("/gmail/")}
assert api == {("GET", "/gmail/v1/users/me/profile"), ("GET", "/gmail/v1/users/me/messages"),
               ("GET", "/gmail/v1/users/me/messages/<id>")}, api
fgo.shutdown(); fgo.server_close()
mail_source.GMAIL_API, station.GMAIL_TOKENS, mail_source.REDIRECT_READ_SECONDS = saved_api, saved_tokens, saved_read_seconds
for k, v in saved_env.items():  # later sections see the environment they had before
    if v is None:
        os.environ.pop(k, None)
    else:
        os.environ[k] = v
fr.shutdown(); fr.server_close()
# --- Gemma's morning brief (pushed at 08:00 by the digest)
class FakeGemma(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        keys = body["response_format"]["json_schema"]["schema"]["required"]
        ans = {k: [{"artist": "Bonobo", "like": "Fred again.."}] if k == "picks" else f"{k} <b>text</b>" for k in keys}
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(ans)}}]}).encode())
    def log_message(self, *a): pass
fg = ThreadingHTTPServer(("127.0.0.1", 0), FakeGemma)
threading.Thread(target=fg.serve_forever, daemon=True).start()
os.environ["LLM_URL"] = f"http://127.0.0.1:{fg.server_port}/v1/chat/completions"
b = station.write_brief(c)
assert b["text"] == "brief <b>text</b>"
fg.shutdown(); fg.server_close()
# --- jobs ordered by score unless asked for date; LinkedIn's "Not Applicable" seniority hidden; Jobs is the start page
c.execute("update jobs set seniority='Not Applicable' where id='1'")
assert "Not Applicable" not in station.job_detail(c, "1")
by_score = station.render(c, "/jobs", {"sort": "score"})
assert 'class=on aria-current=true>score' in by_score and "<h3 class=day>" not in by_score
assert 'class=on aria-current=true>date' in station.render(c, "/jobs") and "<h3 class=day>" in station.render(c, "/jobs")
assert "<h3 class=day>" in station.render(c, "/jobs", {"sort": "date"})
assert ">Jobs</h1>" in station.render(c, "/") and 'href="/jobs" class=on' in station.render(c, "/")
assert "rel=icon" in station.render(c, "/")
assert station.ntfy_icon().endswith("/icon-line.png")
# --- CV + cover letter as one zip; only files that exist, basenames only
import io, zipfile
srv = ThreadingHTTPServer(("127.0.0.1", 0), station.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
os.makedirs(station.FILES, exist_ok=True)
for n in ("cv-z.pdf", "z-cover.pdf"):
    open(os.path.join(station.FILES, n), "wb").write(b"%PDF " + n.encode())
c.execute("update jobs set files=?, go_status='done' where id='1'", (json.dumps(["cv-z.pdf", "z-cover.pdf", "gone.pdf"]),))
st, body = call("/zip/1")
assert st == 200 and sorted(zipfile.ZipFile(io.BytesIO(body)).namelist()) == ["cv-z.pdf", "z-cover.pdf"]
assert call("/zip/nope")[0] == 404 and "/zip/1" in station.job_detail(c, "1")
# --- salary expectation: percentiles from comparable ads, Gemma's range checked before it is kept
for i, pay in enumerate((40000, 45000, 50000, 55000, 60000, 4390, 999999)):  # the last two are implausible: dropped
    station.add_job(c, f"s{i}", "a")
    c.execute("update jobs set location='London, United Kingdom', company=?, title='Data Analyst', jd=?, pre_facts=? where id=?",
              (f"Co{i}", f"Salary £{pay:,} per annum", json.dumps({"archetype": "data_analyst"}), f"s{i}"))
station.add_job(c, "s9", "a")  # a recruiter reposting at 40k counts once, with its other ad
c.execute("update jobs set location='London, United Kingdom', company='Co0', title='Data Analyst', jd='Salary £40,000', "
          "pre_facts=? where id='s9'", (json.dumps({"archetype": "data_analyst"}),))
c.execute("update jobs set location='Leeds, United Kingdom', co_status='scored', co_verdict='PASS', co_score=4.2, "
          "closed_at=null, salary=null, pay=null, jd='We offer a salary of £52,000 plus benefits.', pre_facts=? where id='1'",
          (json.dumps({**F, "archetype": "data_analyst", "salary_per_year": 52000, "currency": "GBP", "years_required": 2}),))
station.fill_pay(c)
j1 = c.execute("select * from jobs where id='1'").fetchone()
m = station.pay_market(c, j1)
assert (m["n"], m["scope"], m["median"], m["p25"], m["p75"]) == (5, "United Kingdom", 50000, 45000, 55000), m
assert "Waiting for analysis" in station.salary_html(j1)
SAL = [{"low": 50000, "high": 56000, "currency": "GBP", "confidence": "medium", "why": "Inside the ad's range."}]
class FakeSal(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert "median 50,000" in body["messages"][1]["content"] or "Employer:" in body["messages"][1]["content"]
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(SAL[0])}}]}).encode())
    def log_message(self, *a): pass
fs = ThreadingHTTPServer(("127.0.0.1", 0), FakeSal)
threading.Thread(target=fs.serve_forever, daemon=True).start()
os.environ["LLM_URL"] = f"http://127.0.0.1:{fs.server_port}/v1/chat/completions"
SAL[0] = {**SAL[0], "position": "somewhere"}  # not one of the five positions: rejected, nothing stored
assert station.estimate_salaries(c).startswith("0 estimated")
c.execute("update jobs set salary=null where id='1'")
SAL[0] = {**SAL[0], "position": "above median"}  # the ad says 52k: never below it, a little above, about 8% wide
assert station.estimate_salaries(c).startswith("1 estimated")
d = station.job_detail(c, "1")
assert "£52,000–£56,000 a year" in d and "just above the market median" in d and "medium confidence" in d, d
assert "Ads seen here: 5 companies in United Kingdom" in d and "This ad: £52,000 (a single figure)" in d
assert d.index("Salary expectation") < d.index("CV and cover letter")  # right after the career-ops summary
fs.shutdown(); fs.server_close(); srv.shutdown(); srv.server_close()
# --- Gemma tracker: labelled calls, the in-flight call, a plain summary
r = [c.execute("select task from llm_calls order by rowid desc limit 1").fetchone()[0]]
assert r[0] == "Salary range for Data Analyst at Acme" or r[0].startswith("Salary range for"), r
station.meta(c, "gemma_now", {"task": "Pre-evaluating X at Y", "at": station.now() - 4, "pid": os.getpid()})
g = station.gemma_status(c)
assert g["summary"].startswith("Now: Pre-evaluating X at Y (") and " s in)." in g["summary"] and "Last hour:" in g["summary"], g["summary"]
c.execute("delete from meta where key='gemma_now'")
assert station.gemma_status(c)["summary"].startswith("Idle right now.")
# --- Adzuna: capped, cached, stated pay only; Gemma kept inside the evidence
ADZ = {"hits": 0, "status": 200}
class FakeAdz(BaseHTTPRequestHandler):
    def do_GET(self):
        ADZ["hits"] += 1
        if ADZ["status"] != 200:
            self.send_response(ADZ["status"]); self.end_headers(); return
        res = [{"salary_min": p - 2000, "salary_max": p + 2000, "salary_is_predicted": "0", "company": {"display_name": f"A{i}"}}
               for i, p in enumerate((40000, 44000, 48000, 52000, 56000, 60000, 64000, 68000, 72000))]
        res.append({"salary_min": 99000, "salary_max": 99000, "salary_is_predicted": "1", "company": {"display_name": "P"}})
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps({"count": 321, "results": res}).encode())
    def log_message(self, *a): pass
fa = ThreadingHTTPServer(("127.0.0.1", 0), FakeAdz)
threading.Thread(target=fa.serve_forever, daemon=True).start()
os.environ.update(ADZUNA_URL=f"http://127.0.0.1:{fa.server_port}", ADZUNA_APP_ID="x", ADZUNA_APP_KEY="y")
station._adz_last[0] = -1e9
c.execute("delete from meta where key like 'adz%'")
j1 = c.execute("select * from jobs where id='1'").fetchone()
z = station.adzuna_for(c, j1)
assert (z["n"], z["median"], z["count"], z["scope"], z["what"]) == (9, 56000, 321, "Leeds", "data analyst"), z
station._adz_last[0] = -1e9
assert station.adzuna_for(c, j1)["median"] == 56000 and ADZ["hits"] == 1  # cached: no second call
SAL[0] = {"position": "top quarter", "confidence": "high", "why": "x"}
c.execute("update jobs set jd='Competitive salary.', pay=null where id='1'")  # no pay in the ad: the market decides
fs = ThreadingHTTPServer(("127.0.0.1", 0), FakeSal)
threading.Thread(target=fs.serve_forever, daemon=True).start()
os.environ["LLM_URL"] = f"http://127.0.0.1:{fs.server_port}/v1/chat/completions"
c.execute("update jobs set salary=null where id='1'")
assert station.estimate_salaries(c).startswith("1 estimated")
a = json.loads(c.execute("select salary from jobs where id='1'").fetchone()[0])
# top quarter: Adzuna p75 64k (weight .16) and ads seen here p75 55k (weight .15) blend to about 59.6k, +-4%
assert (a["low"], a["high"], a["basis"]) == (57000, 62000, "the market evidence") and a["adzuna"]["median"] == 56000, a
assert [x["weight"] for x in a["sources"]] == [51, 49] and a["high"] / a["low"] < 1.1
# a known high payer moves up one position (p75 stays the cap); an ad's own salary is never moved
SAL[0] = {"position": "median", "confidence": "high", "why": "x"}
c.execute("update jobs set salary=null, company='Amazon UK Services' where id='1'")
station.estimate_salaries(c)
a = json.loads(c.execute("select salary from jobs where id='1'").fetchone()[0])
assert a["high_payer"] and a["position"] == "just above the market median" and (a["low"], a["high"]) == (54000, 59000), a
assert "moved up to just above the market median because this employer pays above the market" in station.job_detail(c, "1")
c.execute("update jobs set salary=null, company='Amazonia Cafe' where id='1'")  # whole words only
station.estimate_salaries(c)
assert not json.loads(c.execute("select salary from jobs where id='1'").fetchone()[0])["high_payer"]
c.execute("update jobs set company='Acme', salary=null where id='1'")
SAL[0] = {"position": "top quarter", "confidence": "high", "why": "x"}
station.estimate_salaries(c)  # back to the 57-62k range the answer checks below expect
assert "Adzuna: pay stated by 9 companies" in station.job_detail(c, "1")
# the quoted answer: written only after every range, must name the range, else a plain sentence
assert station.salary_answers(c).startswith("1 answers written")
d = station.job_detail(c, "1")
assert "What are your salary expectations for this role?" in d
assert ("“I&#x27;m targeting a base salary of £57,000–£62,000, depending on the scope of the role and benefits, "
        "and I&#x27;m open to discussing the overall package.”") in d, d[d.index("salary expectations"):][:400]
assert d.index("Adzuna: pay stated") < d.index("“I&#x27;m targeting")  # after the evidence
J = lambda co, ind: {"company": co, "industry": ind}
assert station.depends_on(J("Amazon UK", "Software Development")) == "the level and equity"
assert station.depends_on(J("Oracle", "IT Services and IT Consulting")) == "the level and equity"
assert station.depends_on(J("Ocado Group", "Retail")) == "the scope of the role and benefits"  # no equity outside the list
assert station.depends_on(J("HM Revenue & Customs", "Government Administration")) == "the pay band"
assert station.depends_on(J("M&G", "Financial Services")) == "the bonus and benefits"
assert station.depends_on(J("Infosys", "IT Services and IT Consulting")) == "the scope of the role and benefits"
c.execute("delete from meta where key like 'adz:%'")
station.meta(c, "adzuna_use", {"day": datetime.now().strftime("%Y-%m-%d"), "n_day": 150, "month": datetime.now().strftime("%Y-%m"), "n_month": 150})
assert station.adzuna_for(c, j1) == {} and ADZ["hits"] == 1  # daily cap: no call made
station.meta(c, "adzuna_use", {})
ADZ["status"] = 503
try:
    station.adzuna_for(c, j1); assert False
except station.AdzunaLater:
    pass
assert "Adzuna: " in station.gemma_status(c)["summary"]
# relay through the PC worker: queued, handed out once (counted), stored from the PC's answer
ADZ["status"] = 200
os.environ["ADZUNA_VIA"] = "pc"
c.execute("delete from meta where key like 'adz%'")
try:
    station.adzuna_for(c, j1); assert False
except station.AdzunaQueued:
    pass
w1 = station.work_for_pc(c)["adzuna"]
assert len(w1) == 1 and w1[0]["params"]["where"] == "Leeds" and station.work_for_pc(c)["adzuna"] == []
assert station.meta(c, "adzuna_use")["n_day"] == 1
res = json.load(urllib.request.urlopen(f"{os.environ['ADZUNA_URL']}/gb/search/1"))
srv = ThreadingHTTPServer(("127.0.0.1", 0), station.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
assert call("/api/adzuna", {"key": w1[0]["key"], "result": res})[0] == 401
st, _ = call("/api/adzuna", {"key": w1[0]["key"], "result": res}, token="t0ken")
assert st == 200 and station.adzuna_for(c, j1)["median"] == 56000 and not station.meta(c, "adzuna_want")
os.environ.pop("ADZUNA_VIA"); srv.shutdown(); srv.server_close()
fa.shutdown(); fa.server_close(); fs.shutdown(); fs.server_close()
for k in ("ADZUNA_URL", "ADZUNA_APP_ID", "ADZUNA_APP_KEY"):
    os.environ.pop(k)
# --- Needs attention items link to where the issue is; optional extra pages (EXTRAS) plug into the nav, routes and brief
import sys, types, unittest.mock as um
fx = types.ModuleType("fake_extra")
fx.TAB, fx.SCHEMA = (1, "/fake", "Fake"), "create table if not exists fake(x);"
fx.render = lambda c, q: ("Fake page", station.chip("fake chip"), "<p>fake body</p>")
fx.owns = lambda p: "fake" in p
fx.problems = lambda c, since: ["a fake problem"]
fx.NET = (("fake-net", 60, lambda c: "fake net ran"),)
fx.daily = lambda c: "fake daily"
fx.form = lambda h, c, u, data: u.path == "/fake-form" and (h.send(200, data.get("x", ""), "text/plain") or True)
fx.get = lambda h, u: u.path == "/fake.txt" and (h.send(200, "fake route", "text/plain") or True)
sys.modules["fake_extra"] = fx
os.environ["EXTRAS"] = "fake_extra"
assert [t for _, t in station.tabs()] == ["Jobs", "Fake", "Server"]
assert ">Fake page</h1>" in station.render(c, "/fake") and "fake body" in station.render(c, "/fake")
assert station.db().execute("select count(*) from fake").fetchone()[0] == 0
assert "a fake problem" in station.brief_facts(c)["problems"]
assert station.collect(c)["fake-net"] == "fake net ran"
station.meta(c, "daily_done", {})
with um.patch.object(station, "write_brief", lambda c: None):  # the daily hook runs after 05:00
    msg = station.daily_once(c)
assert msg == ("1 daily: fake daily" if station.datetime.now().hour >= 5 else "0")
srv = ThreadingHTTPServer(("127.0.0.1", 0), station.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
assert call("/fake.txt") == (200, b"fake route") and call("/fake")[0] == 200 and call("/nope.txt")[0] == 404
assert call("/fake-form", {"x": "posted"}) == (200, b"posted")
srv.shutdown(); srv.server_close()
os.environ.pop("EXTRAS")
assert [t for _, t in station.tabs()] == ["Jobs", "Server"]
# --- closed by the employer: both LinkedIn signals must agree; applied jobs only get a note
assert station.linkedin_state('<h3>No longer accepting applications</h3>') == "closed"
assert station.linkedin_state('<a class="public_jobs_apply-link-onsite">Apply</a>') == "open"
assert station.linkedin_state('No longer accepting applications <a class="apply-button">') is None  # unclear: unchanged
for gone in ("This job is no longer available", "The position has been filled.", "This role is closed"):
    assert station.GONE_TEXT.search(gone), gone
for live in ("Once the application form has been filled out, we reply", "a closed-loop control role", "Apply now"):
    assert not station.GONE_TEXT.search(live), live
station.add_job(c, "g1", "a"); station.add_job(c, "g2", "a")
c.execute("update jobs set fetched_at=?, applied_at=? where id='g2'", (station.now(), station.now()))
station.mark_gone(c, "g1"); station.mark_gone(c, "g2")
g1, g2 = (c.execute("select * from jobs where id=?", (i,)).fetchone() for i in ("g1", "g2"))
assert g1["gone_at"] and g1["closed_at"] and g2["gone_at"] and not g2["closed_at"]  # applied: not closed, just noted
c.execute("update jobs set title='T', company='C', fetched_at=? where id='g1'", (station.now(),))
assert "The employer stopped accepting applications" in station.job_detail(c, "g1")
station.act(c, "g1", "reopen")
assert c.execute("select gone_at, closed_at from jobs where id='g1'").fetchone()[:] == (None, None)
station.liveness = lambda j: "closed"
c.execute("update jobs set co_status='scored', go_status=null where id='g1'")
station.act(c, "g1", "go")  # a dead posting never reaches the PC
assert c.execute("select go_status, gone_at is not null from jobs where id='g1'").fetchone()[:] == (None, 1)
c.execute("update jobs set gone_at=null, closed_at=null, checked_at=null, seen_at=?, co_verdict='PASS' where id in ('g1','g2')", (station.now(),))
c.execute("update jobs set checked_at=? where id not in ('g1','g2')", (station.now(),))
station.time.sleep, real_sleep = (lambda s: None), station.time.sleep
assert station.check_closed(c) == "2 checked, 2 closed by the employer"
station.time.sleep = real_sleep
assert c.execute("select closed_at is not null from jobs where id='g1'").fetchone()[0] == 1
station.liveness = lambda j: "open"
# --- job boards: Experian (SmartRecruiters list + details) and Google (embedded data), duplicates, closures
SR_LIST = {"totalFound": 2, "content": [
    {"id": "111", "name": "Data Scientist", "releasedDate": "2026-12-15T16:03:07.544Z", "location": {"city": "London", "country": "gb"},
     "experienceLevel": {"label": "Associate"}},
    {"id": "222", "name": "Head of Marketing", "releasedDate": "2026-12-15T10:00:00Z", "location": {"city": "London", "country": "gb"}}]}
SR_DETAIL = {"postingUrl": "https://jobs.smartrecruiters.com/Experian/111-data-scientist",
             "jobAd": {"sections": {"jobDescription": {"text": "<p>Build <b>models</b>.</p>"}, "qualifications": {"text": "<ul><li>Python</li></ul>"}}}}
grow = [["9001", "Data Analyst, Ads", "https://apply", [None, "<ul><li>Analyse ads</li></ul>"], [None, "<p>SQL</p>"], "x", None,
         "Google", "en-US", [["London, UK", [], "London", "", "England", "GB"]], [None, "<p>About the team</p>"], [2], [1797413906, 0]],
        ["9003", "Data Scientist, Search", "https://apply", [None, "x"], [None, ""], "x", None, "Google", "en-US",
         [["Mountain View, CA, USA", [], "Mountain View", "", "CA", "US"]], [None, ""], [2], [1797413906, 0]],
        ["9002", "Account Manager", "https://apply", [None, ""], [None, ""], "x", None, "Google", "en-US", [], [None, ""], [2], [1797413906, 0]]]
G_PAGE = ("<script>AF_initDataCallback({key: 'ds:0', hash: '1', data:[1], sideChannel: {}});"
          "AF_initDataCallback({key: 'ds:1', hash: '2', data:" + json.dumps([grow, None, 2, 20]) + ", sideChannel: {}});</script>")
real_get = station.get
def fake_get(url, timeout=30):
    if "smartrecruiters" in url:
        return json.dumps(SR_DETAIL if "/postings/111" in url else SR_LIST).encode(), "application/json"
    if "seeMoreJobPostings" in url:
        assert "f_C=10667" in url and "f_TPR=r86400" in url, url
        return LI_PAGE.encode(), "text/html"
    if "google.com/about/careers" in url:
        return G_PAGE.encode(), "text/html"
    raise OSError("offline")
station.get = fake_get
station.time.sleep, real_sleep = (lambda s: None), station.time.sleep
LI_PAGE = ('<li><div data-entity-urn="urn:li:jobPosting:5550001"><h3 class="base-search-card__title">\n Data Scientist, Ads </h3>'
           '<h4 class="base-search-card__subtitle"><a href="x">\n Meta </a></h4><span class="job-search-card__location">London, England, United Kingdom</span></div></li>'
           '<li><div data-entity-urn="urn:li:jobPosting:5550002"><h3 class="base-search-card__title">Recruiter</h3>'
           '<h4 class="base-search-card__subtitle"><a href="x">Meta</a></h4><span class="job-search-card__location">London</span></div></li>')
station.meta(c, "sources", [dict(station.DEFAULT_SOURCES[0]), dict(station.DEFAULT_SOURCES[1], queries=["data", "analytics"])])
rep = station.collect_sources(c)
assert rep == "Experian: 1 new; Google: 1 new", rep
e1 = c.execute("select * from jobs where id='sr:Experian:111'").fetchone()
assert e1["title"] == "Data Scientist" and "Build models." in e1["jd"] and "Python" in e1["jd"] and e1["url"].endswith("111-data-scientist")
assert e1["source"] == "Experian" and e1["fetched_at"] and e1["fetch_error"] is None and e1["location"] == "London, GB"
g1 = c.execute("select * from jobs where id='google:9001'").fetchone()
assert g1["location"] == "London, UK" and "Analyse ads" in g1["jd"] and "About the team" in g1["jd"] and g1["company"] == "Google"
assert "Open on Experian" in station.job_detail(c, "sr:Experian:111")
assert station.collect_sources(c) == "Experian: 0 new; Google: 0 new"  # nothing twice
SR_LIST = {"totalFound": 1, "content": [SR_LIST["content"][1]]}  # 111 left Experian's board: closed
assert station.collect_sources(c) == "Experian: 0 new, 1 closed; Google: 0 new"
assert c.execute("select gone_at is not null from jobs where id='sr:Experian:111'").fetchone()[0] == 1
# the same job arriving later as a LinkedIn alert is hidden as a duplicate
assert station.duplicate_of(c, {"id": "777", "company": "Google UK", "title": "Data Analyst, Ads", "location": "London, England, United Kingdom"}) == "google:9001"
assert station.duplicate_of(c, {"id": "778", "company": "Google", "title": "Data Analyst, Search", "location": "London"}) is None
station.meta(c, "sources", [station.DEFAULT_SOURCES[2]])  # Meta via LinkedIn search: queued for fetch_jobs
assert station.collect_sources(c) == "Meta: 1 new"
m1 = c.execute("select * from jobs where id='5550001'").fetchone()
assert m1["source"] == "Meta" and m1["fetched_at"] is None and not c.execute("select 1 from jobs where id='5550002'").fetchone()
assert station.collect_sources(c) == ""  # polled every 20 minutes, not every run
station.get, station.time.sleep = real_get, real_sleep
c.execute("delete from meta where key='sources'")
# --- a push for a fresh board find that passes pre-evaluation, once
PUSHED = []
class FakeNtfy(BaseHTTPRequestHandler):
    def do_POST(self):
        PUSHED.append((dict(self.headers), self.rfile.read(int(self.headers["Content-Length"])).decode()))
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
fn = ThreadingHTTPServer(("127.0.0.1", 0), FakeNtfy)
threading.Thread(target=fn.serve_forever, daemon=True).start()
os.environ["NTFY_URL"] = f"http://127.0.0.1:{fn.server_port}/station"
c.execute("update jobs set pre_verdict='PASS', pre_score=4.1, seen_at=?, alerted_at=null, closed_at=null where id='google:9001'", (station.now(),))
assert station.alert_new(c) == 1 and station.alert_new(c) == 0
h, body = PUSHED[0]
assert h["Title"] == "New job match" and h["Click"] == "https://www.google.com/about/careers/applications/jobs/results/9001"
assert body.startswith("Data Analyst, Ads\nGoogle · London") and "4.1/5 (strong)" in body
assert any(x["name"] == "Google" and x.get("seen") == 2 or x["name"] == "Google" for x in station.sources_status(c))
os.environ.pop("NTFY_URL"); fn.shutdown(); fn.server_close()
# --- adding a company: the hiring system is recognised from the link (or the links inside its careers page)
D = station.detect_source
assert D("Acme", "https://boards.greenhouse.io/acme")["id"] == "acme"
assert D("Acme", "https://job-boards.greenhouse.io/acme/jobs/123")["type"] == "greenhouse"
assert D("Spotify", "https://jobs.lever.co/spotify")["id"] == "spotify" and D("X", "https://jobs.eu.lever.co/x").get("eu")
assert D("Linear", "https://jobs.ashbyhq.com/linear")["type"] == "ashby"
assert D("Experian", "https://www.smartrecruiters.com/Experian/59c5-join-our-community")["id"] == "Experian"
assert D("Experian", "https://jobs.smartrecruiters.com/Experian/744000")["id"] == "Experian"
w = D("Exp", "https://experian.wd5.myworkdayjobs.com/en-US/ExperianCareers/job/London/Data-Scientist_R123")
assert (w["host"], w["tenant"], w["site"]) == ("experian.wd5.myworkdayjobs.com", "experian", "ExperianCareers"), w
GH = {"jobs": [{"id": 1, "title": "Data Analyst", "location": {"name": "London, UK"}, "absolute_url": "https://gh/1",
                "first_published": "2026-12-16T09:00:00Z", "content": "&lt;p&gt;Use SQL&lt;/p&gt;"},
               {"id": 2, "title": "Data Analyst", "location": {"name": "Berlin, Germany"}, "absolute_url": "https://gh/2", "content": ""}]}
WD_LIST = {"jobPostings": [{"title": "Data Scientist", "externalPath": "/job/London/Data-Scientist_R9", "locationsText": "London, United Kingdom"}]}
WD_INFO = {"jobPostingInfo": {"jobDescription": "<p>Models</p>", "startDate": "2026-12-15", "externalUrl": "https://wd/R9", "location": "London"}}
def fake_get2(url, timeout=30):
    if "careers.acme.example" in url:
        return b'<a href="https://boards.greenhouse.io/acmeco">Jobs</a>', "text/html"
    if "boards-api.greenhouse.io/v1/boards/acmeco" in url:
        return json.dumps(GH).encode(), "application/json"
    if "/wday/cxs/" in url:
        return json.dumps(WD_INFO).encode(), "application/json"
    raise OSError("offline")
real_post = station.post_json
station.get, station.post_json = fake_get2, (lambda url, body, timeout=30: WD_LIST)
station.time.sleep, real_sleep = (lambda s: None), station.time.sleep
assert station.add_source(c, "Acme", "https://careers.acme.example/") .startswith("Added Acme (Greenhouse): 1 UK roles")
assert station.add_source(c, "Acme", "https://careers.acme.example/") == "Acme is already a source."
assert station.add_source(c, "Nope", "https://nothing.example/").startswith("Couldn't tell")
assert station.add_source(c, "WD", "https://wdco.wd3.myworkdayjobs.com/en-US/Careers").startswith("Added WD (Workday): 1 UK roles")
station.meta(c, "sources", [s for s in station.sources(c) if s["name"] in ("Acme", "WD")])
rep = station.collect_sources(c)
assert rep == "Acme: 1 new; WD: 1 new", rep
a1 = c.execute("select * from jobs where id='gh:acmeco:1'").fetchone()
assert a1["jd"] == "Use SQL" and a1["location"] == "London, UK" and not c.execute("select 1 from jobs where id='gh:acmeco:2'").fetchone()
wd = c.execute("select * from jobs where id='wd:wdco:R9'").fetchone()
assert wd["jd"] == "Models" and wd["url"] == "https://wd/R9" and wd["posted"].startswith("15 Dec")
assert station.remove_source(c, "WD").startswith("Removed WD") and [s["name"] for s in station.sources(c)] == ["Acme"]
station.meta(c, "sources_msg", "Added Acme")
jp = station.render(c, "/jobs")
assert "Added Acme" in jp and "Add a company" in jp and "<b>Acme</b> · Greenhouse" in jp and "SmartRecruiters" not in jp and "Added Acme" not in station.render(c, "/jobs")
station.get, station.time.sleep, station.post_json = real_get, real_sleep, real_post
c.execute("delete from meta where key='sources'")
# --- LinkedIn gate: spaced requests, a 429 pauses every LinkedIn request, other sites unaffected
station.LI_GATE = os.path.join(tmp, "li_gate.json")
calls, waits = [], []
def fake_raw(url, timeout=30):
    calls.append(url)
    if "throttle" in url:
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)
    return b"ok", "text/html"
real_raw, real_sleep = station._get, station.time.sleep
station._get, station.time.sleep = fake_raw, (lambda s: waits.append(s))
station.get("https://www.linkedin.com/a"); station.get("https://www.linkedin.com/b")
assert waits[-1] > 15, waits  # the second waited for the 20 s spacing
try:
    station.get("https://www.linkedin.com/throttle"); assert False
except urllib.error.HTTPError as e:
    assert e.code == 429
g = station.li_gate()
assert g["strikes"] == 1 and 290 < g["pause_until"] - time.time() <= 300
n = len(calls)
try:
    station.get("https://www.linkedin.com/c"); assert False
except station.LinkedInPaused as e:
    assert e.code == 429 and len(calls) == n  # refused without touching LinkedIn
assert station.get("https://example.com/x")[0] == b"ok"  # other sites are not gated
json.dump({**g, "pause_until": 0, "strikes": 1}, open(station.LI_GATE, "w"))
try:
    station.get("https://www.linkedin.com/throttle")
except urllib.error.HTTPError:
    pass
assert 590 < station.li_gate()["pause_until"] - time.time() <= 600  # second strike: 10 minutes
os.remove(station.LI_GATE)
station._get, station.time.sleep = real_raw, real_sleep

# --- LinkedIn search takes turns: one query per run, window since that query last got through
src = {"name": "LI test", "type": "linkedin", "location": "United Kingdom", "queries": ["data scientist", "data analyst"]}
seen_urls = []
station.get, keep_get = (lambda url, timeout=30: (seen_urls.append(url) or (b"", "text/html"))), station.get
station.from_linkedin(src, c); station.from_linkedin(src, c); station.from_linkedin(src, c)
assert ["data+scientist" in u for u in seen_urls] == [True, False, True] and "f_TPR=r86400" in seen_urls[0]
assert "f_TPR=r3600" in seen_urls[2]  # got through moments ago: an hour's window is enough
station.get = keep_get

# --- PC relay: searches handed out hourly, pages and searches posted back are stored like the server's own
station.meta(c, "sources", [src])
c.execute("delete from meta where key='li_relay_at'")  # earlier work_for_pc calls already took this hour's turn
w = station.work_for_pc(c)["linkedin"]
assert len(w["search"]) == 2 and station.work_for_pc(c)["linkedin"]["search"] == []
station.save_linkedin(c, {"kind": "search", "name": "LI test", "q": "data analyst", "html": LI_PAGE.replace("5550001", "5550101")})
assert c.execute("select source from jobs where id='5550101'").fetchone()[0] == "LI test"
assert "via" in station.meta(c, "source:LI test")
station.save_linkedin(c, {"kind": "page", "id": "5550101", "status": 404})
assert c.execute("select fetch_error from jobs where id='5550101'").fetchone()[0] == "closed"
c.execute("delete from meta where key='sources'")

# --- guardrails: made-up numbers and made-up skills are rejected
assert station.numbers_grounded("Median is 50,000 in London", "median 50000, p75 55,000")
assert not station.numbers_grounded("Expect 62,000", "median 50000, p75 55,000")
assert station.numbers_grounded("Two roles, 4.0 rating", "score 4") and station.numbers_grounded("no numbers", "")
JD = "We use Python and SQL daily, dashboards in Power BI; A/B testing a plus. 3 years experience."
assert station.grounded_skills(["Python", "SQL", "Power BI", "Kubernetes", "3 years experience", "A/B testing"], JD) == \
    ["python", "sql", "powerbi", "a/b testing"]
c.execute("insert or replace into jobs(id, url, alert, seen_at, title, company, jd, pre_verdict) values('sk1','u','a',?,?,?,?,?)",
          (station.now(), "Data Analyst", "SkillCo", JD * 3, "PASS"))
real_llm = station.llm_json
station.llm_json = lambda *a, **k: {"skills": ["Python", "Spark", "SQL"]}  # Spark isn't in the ad
assert station.extract_skills(c, budget=60).startswith(str(c.execute("select count(*) from jobs where skills is not null").fetchone()[0]))
assert json.loads(c.execute("select skills from jobs where id='sk1'").fetchone()[0]) == ["python", "sql"]
assert any(r["skill"] == "python" for r in station.market(c)["rows"])
station.llm_json = real_llm

# --- calibration: fitted on old verdicts, tested on newer ones, used only if it agrees with career-ops more often
c.execute("delete from jobs where id like 'cal%'")
FF = {"archetype": "data_analyst", "years_required": 1, "no_sponsorship": False, "needs_dutch_or_german": False,
      "security_clearance": False, "fully_remote": False, "high_travel": False, "salary_per_year": 0, "currency": "none",
      "cv_match": 4, "missing_tools": []}
for i in range(120):  # Gemma likes Bengaluru jobs; career-ops fails nearly all of them. London it agrees with.
    blr = i % 2 == 0
    c.execute("insert into jobs(id, url, alert, seen_at, title, company, location, jd, pre_facts, co_status, co_score, "
              "co_verdict, co_at) values(?,?,?,?,?,?,?,?,?,'scored',?,?,?)",
              (f"cal{i}", "u", "a", station.now() - 30 * 86400, "Data Analyst", f"C{i}",
               "Bengaluru, Karnataka, India" if blr else "London, England, United Kingdom", "x", json.dumps(FF),
               2.2 if blr else 4.0, "FAIL" if blr else "PASS", 1000 + i))
r = station.calibrate(c)
cal = station.meta(c, "calib")
assert cal["accepted"] and cal["agree_cal"] > cal["agree_raw"], cal
blr_adj = [t for t in cal["live"]["table"] if t["level"] == "Bengaluru"][0]
assert blr_adj["adj"] == -0.5 and blr_adj["n"] == 60 and blr_adj["passed"] == 0  # capped at half a point
jb = c.execute("select * from jobs where id='cal0'").fetchone()
s0, v0, why = station.calibrated(c, jb, FF)
assert "Bengaluru -0.5 (career-ops passed 0 of 60)" in why and s0 < station.score_job(jb, FF)[0]
# with no real pattern the table is not used
c.execute("update jobs set co_score=3.0, co_verdict='MARGINAL' where id like 'cal%'")
c.execute("delete from meta where key='calib'")
station.calibrate(c)
cal = station.meta(c, "calib")
assert not cal["accepted"] and cal["live"] is None and "kept" in station.calibrate(c)
c.execute("delete from jobs where id like 'cal%'"); c.execute("delete from meta where key in ('calib', 'calib_log')")

# --- Gemma's queue: new jobs first, salaries next; heat guard pauses everything
names = [n for n, _ in station.gemma_steps(c)]
assert names[:4] == ["calibrate", "pre-eval", "salary", "answers"] and names.index("skills") > names.index("salary")
real_health = station.health
station.health = lambda c: {"low": False, "hot": True, "batt": {}}
assert station.too_hot(c) == "CPU hot"
station.health = lambda c: {"low": False, "hot": False, "batt": {"temperature": 43}}
assert station.too_hot(c) == "battery warm"
station.health = lambda c: {"low": False, "hot": False, "batt": {"temperature": 30}}
assert station.too_hot(c) is None
station.health = real_health
assert station.did("3 read, 0 waiting") and not station.did("0 judged, 0 waiting") and not station.did("idle")
# --- salary: the ad's own pay is read by code and respected; ranges stay tight; no evidence, no number
real_llm = station.llm_json
POS = ["median"]
station.llm_json = lambda system, text, *a, **k: {"position": POS[0], "confidence": "high", "why": "Fits the ask."}
c.execute("delete from meta where key like 'adz%'")
os.environ.pop("ADZUNA_APP_ID", None); os.environ.pop("ADZUNA_APP_KEY", None)
def est(jd, company="Rangeco", loc="London, United Kingdom", title="Data Analyst"):
    c.execute("insert or replace into jobs(id, url, alert, seen_at, title, company, location, jd, pre_facts, co_status, co_verdict) "
              "values('sal1','u','a',?,?,?,?,?,?,'scored','PASS')", (station.now(), title, company, loc, jd,
              json.dumps({**F, "archetype": "data_analyst"})))
    return station.estimate_salary(c, c.execute("select * from jobs where id='sal1'").fetchone())
a = est("Salary: £35,000 – £45,000 per annum")  # the reported bug: the old range sat below the ad (31-38k)
assert 35000 <= a["low"] < a["high"] <= 45000 and (a["low"], a["high"]) == (38000, 42000) and a["basis"] == "the ad's own range", a
POS[0] = "top quarter"
assert est("£35,000 - £45,000")["high"] == 45000  # never above the ad's top
POS[0] = "median"
a = est("Salary £40,000 to £150,000")  # a 40-150k band says little: the market (ads seen here, median 50k) places it
assert a["basis"].endswith("placed by the market because the band is wide") and (a["low"], a["high"]) == (48000, 52000), a
assert a["market"]["median"] == 50000 and isinstance(a["market"]["median"], int)
a = est("up to £60,000 DOE")
assert a["high"] <= 60000 and a["basis"] == "the ad's ceiling", a
a = est("Competitive.", loc="Reykjavik, Iceland")  # nothing to go on: no made-up range
assert a["low"] is None and "no range is given" in a["none"] and "learn more" in station.salary_answer(c, {"salary": json.dumps(a), "company": "X", "industry": ""})
# this employer's other ads count most, brought up to today's money with the pay trend
for i, pay in enumerate((60000, 62000)):
    c.execute("insert or replace into jobs(id, url, alert, seen_at, title, company, location, jd, pre_facts) values(?,?,?,?,?,?,?,?,?)",
              (f"hist{i}", "u", "a", station.now() - 365 * 86400, "Data Analyst", "Rangeco Ltd", "Leeds, United Kingdom",
               f"Salary £{pay:,}", json.dumps({"archetype": "data_analyst"})))
station.fill_pay(c)
station.meta(c, "adzh:gb:data analyst:London", {"at": station.now(), "m": {"growth": 0.05, "scope": "London"}})
for k in ("adz:gb:data analyst:London", "adz:gb:data analyst:"):  # Adzuna search already answered: no ads with pay
    station.meta(c, k, {"at": station.now(), "m": {}})
os.environ["ADZUNA_VIA"] = "pc"
a = est("Competitive.")
co = station.company_pay(c, c.execute("select * from jobs where id='sal1'").fetchone(), 0.05)
assert co["n"] == 2 and co["median"] == 65100, co  # 62,000 a year ago, +5%
assert a["sources"][0]["name"] == "this employer's other ads" and a["sources"][0]["weight"] > 50 and a["trend"]["growth"] == 0.05, a
os.environ.pop("ADZUNA_VIA")
want = station.meta(c, "adzuna_want") or {}
c.execute("delete from meta where key in ('adzuna_want', 'adzh:gb:data analyst:London') or key like 'adz:gb:%'")
# the PC's history answer becomes a trend: last 3 months against a year earlier, capped
mon = {f"2026-{m:02d}": 50000 + 500 * m for m in range(1, 13)}
assert station.trend_store(c, "adzh:t", {"month": mon}, "London")["growth"] == round((50000 + 5500) / (50000 + 1000) - 1, 3)
assert station.trend_store(c, "adzh:t", {"month": {**mon, "2026-12": 99999, "2026-11": 99999, "2026-10": 99999}}, None)["growth"] == 0.1
# pre-evaluation keeps the code's read of the pay, not Gemma's (Bending Spoons came out in euros)
c.execute("delete from jobs where id in ('sal1', 'hist0', 'hist1')")
station.llm_json = real_llm
# --- pay is compared within a level: graduate roles are never priced from all-level market pay
L = lambda title, sen="": station.level({"title": title, "seniority": sen})
assert [L("Graduate Machine Learning Engineer"), L("Junior Data Analyst"), L("Senior Data Scientist"), L("Data Scientist"),
        L("Data Analyst", "Entry level"), L("Data Science Intern")] == ["entry", "entry", "senior", "mid", "entry", "entry"]
F2 = json.dumps({"archetype": "ml_engineer"})
assert station.level_what({"title": "Graduate AI and Machine Learning", "pre_facts": F2, "seniority": ""}) == "graduate machine learning engineer"
assert station.level_what({"title": "Junior ML Engineer", "pre_facts": F2, "seniority": ""}) == "junior machine learning engineer"
assert station.level_what({"title": "ML Engineer", "pre_facts": F2, "seniority": ""}) == "machine learning engineer"
# --- your experience caps the position Gemma picks (it placed a junior-to-mid candidate in the top quarter)
os.environ["CANDIDATE"] = "junior to mid data analyst, MSc 2025"
assert station.candidate_level() == "junior-mid"
os.environ["CANDIDATE_LEVEL"] = "entry"; assert station.candidate_level() == "entry"; os.environ.pop("CANDIDATE_LEVEL")
real_llm = station.llm_json
station.llm_json = lambda system, text, *a, **k: {"position": "top quarter", "confidence": "high", "why": "Strong fit."}
for title, want_pos in (("Data Analyst", "the market median"), ("Senior Data Analyst", "the bottom quarter of the market"),
                        ("Graduate Data Analyst", "the top quarter of the market")):
    a = est("Salary: £40,000 - £60,000", title=title)
    assert a["position"] == want_pos and bool(a["capped"]) == (want_pos != "the top quarter of the market"), (title, a)
assert "held at the market median for your experience (junior-mid applying to a mid-level role)" in est("£40,000 - £60,000")["capped"]
station.llm_json = real_llm
os.environ.pop("CANDIDATE")
c.execute("delete from jobs where id='sal1'")
# --- pay written without a £ sign is read; contract rates and huge bands never feed the market
v = station.stated_pay("Commission : No\n\nMinimum Salary : 40,000\n\nMaximum Salary : 50,000")  # Verisk's wording
assert (v["lo"], v["hi"], v["cur"]) == (40000, 50000, "GBP"), v
assert station.stated_pay("Salary: 35,000-45,000 EUR")["cur"] == "EUR" and station.stated_pay("We have 40,000 customers") is None
assert station.stated_pay("Salary: 40,000 - 50,000", "EUR")["cur"] == "EUR"  # no code: the job's country decides
assert not station.salary_like({"lo": 450, "hi": 500, "per": "day"}) and not station.salary_like({"lo": 40000, "hi": 150000, "per": "year"})
assert station.salary_like({"lo": 45000, "hi": 55000, "per": "year"}) and station.salary_like({"lo": 45000, "hi": None, "per": "year"})
# --- Jobs page: searchable cards, a search box, Home links straight to the job
jp_ = station.render(c, "/jobs")
assert 'id=jq' in jp_ and 'data-q="' in jp_ and "<p class=hits id=hits hidden></p>" in jp_ and "data-k=orange" in jp_
assert jp_.index("<p class=hits") < jp_.index("<section class=list")
# --- newest first unless asked; "CV ready" holds CVs still to send and those on the way
assert jp_ == station.render(c, "/jobs", {"sort": "date"}) and 'href="/jobs?sort=score"' in jp_ and 'href="/jobs?" class=on' in jp_
for i, extra in (("cvA", {}), ("cvB", {"applied_at": 5}), ("cvC", {"applied_at": 5, "outcome": "rejected"}), ("cvD", {"closed_at": 5}),
                 ("cvE", {"go_status": "requested"}), ("cvF", {"go_status": "running"}), ("cvG", {"go_status": "error"})):
    row = {"id": i, "title": i, "company": "Co", "location": "Leeds", "seen_at": station.now(), "co_status": "scored", "co_verdict": "PASS",
           "co_score": 4, "go_status": "done", **extra}
    c.execute(f"insert into jobs({','.join(row)}) values({','.join('?' * len(row))})", list(row.values()))
page_ = station.render(c, "/jobs")
cv_ = page_.split("data-b=cv hidden>")[1].split("</section>")[0]
assert set(re.findall(r'data-id="(cv.)"', cv_)) == {"cvA", "cvE", "cvF"} and "CV queued" in cv_, cv_
assert "to send, 2 on the way" in page_
c.execute("delete from jobs where id like 'cv_'")
# --- public door: only Cloudflare-signed logins by the owner, and no worker or notification routes
import access, base64, hashlib
def prime(a):  # two fixed Mersenne primes make a throwaway test key
    return 2 ** a - 1
p_, q_ = prime(1279), prime(2203)
N_, E_ = p_ * q_, 65537
D_ = pow(E_, -1, (p_ - 1) * (q_ - 1))
enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def token(d=D_, alg="RS256", kid="k1", **over):
    claims = {"aud": ["app"], "iss": "https://t.cloudflareaccess.com", "email": "Me@example.com", "exp": time.time() + 60, "nbf": 0, **over}
    body = enc(json.dumps({"alg": alg, "kid": kid}).encode()) + "." + enc(json.dumps(claims).encode())
    size = (N_.bit_length() + 7) // 8
    dig = access.SHA256 + hashlib.sha256(body.encode()).digest()
    m = int.from_bytes(b"\0\1" + b"\xff" * (size - len(dig) - 3) + b"\0" + dig)
    return body + "." + enc(pow(m, d, N_).to_bytes(size))
assert not access.allowed(token())  # nothing configured: shut
os.environ.update(ACCESS_TEAM="t.cloudflareaccess.com", ACCESS_AUD="app", ACCESS_EMAIL="me@example.com")
access.KEYS["k1"], access.LAST[0] = (N_, E_), time.time()
good = token()
assert access.allowed(good)
h_, b_, s_ = good.split(".")
forged = enc(json.dumps({"aud": "app", "iss": "https://t.cloudflareaccess.com", "email": "me@example.com", "exp": 9e9}).encode())
for bad in (None, "", "a.b.c", f"{h_}.{forged}.{s_}", token(d=D_ + 2), token(alg="none"), token(alg="HS256"), token(kid="k2"),
            token(aud=["other"]), token(iss="https://evil.example"), token(email="you@example.com"), token(exp=time.time() - 5)):
    assert not access.allowed(bad), bad
prv = ThreadingHTTPServer(("127.0.0.1", 0), station.Handler)
threading.Thread(target=prv.serve_forever, daemon=True).start()
base2 = f"http://127.0.0.1:{prv.server_port}"
pub = ThreadingHTTPServer(("127.0.0.1", 0), station.PublicHandler)
threading.Thread(target=pub.serve_forever, daemon=True).start()
def public(path, tok=good, data=None, **h):
    req = urllib.request.Request(f"http://127.0.0.1:{pub.server_port}{path}", data, {"Cf-Access-Jwt-Assertion": tok or "", **h})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers)
for p in ("/jobs", "/server", "/api/stats", "/icon.png", "/files/cv-1.pdf", "/api/work"):
    assert public(p, None)[0] == 403, p
st, hd = public("/jobs")
assert st == 200 and hd["X-Frame-Options"] == "DENY" and hd["Cache-Control"] == "private, no-store", (st, hd)
auth = {"Authorization": "Bearer " + os.environ["WORKER_TOKEN"]}
assert public("/api/work", **auth)[0] == 404 and public("/api/go", data=b"{}", **auth)[0] == 404 and public("/notify", data=b"{}")[0] == 404
assert public("/act", data=b"a=x", Origin="https://evil.example")[0] == 403  # another site can't press buttons with your login
# --- both doors serve the same app: a page differs only where a private page is hidden
for path in ("/jobs", "/jobs?sort=score", "/job/1"):
    bodies = [urllib.request.urlopen(urllib.request.Request(u + path, headers=h), timeout=10).read()
              for u, h in ((f"http://127.0.0.1:{pub.server_port}", {"Cf-Access-Jwt-Assertion": good}), (base2, {}))]
    assert bodies[0] == bodies[1], path
pub.shutdown(); pub.server_close(); prv.shutdown(); prv.server_close()
# --- scoring profiles: loading
import scoring_profile
DEFAULT = json.load(open(scoring_profile.DEFAULT_PATH, encoding="utf-8"))
_n = [0]
def profile_file(prof, folder=tmp):
    """Write a profile to a fresh file and return its path (a new name each time, so no cached copy is reused)."""
    _n[0] += 1
    p = os.path.join(folder, f"profile-{_n[0]}.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(prof, fh)
    return p
def use_profile(prof):
    os.environ["PROFILE"] = profile_file(prof)
assert scoring_profile.path() == scoring_profile.DEFAULT_PATH and scoring_profile.active() == DEFAULT  # no PROFILE: the default
use_profile({"max_years": 2})
assert scoring_profile.active()["max_years"] == 2 and scoring_profile.active()["flags"] == DEFAULT["flags"]  # the rest inherited
assert station.score_job(job("Data Analyst", "London, United Kingdom"), {**F, "years_required": 3})[1] == "FAIL"
p = os.environ["PROFILE"]
with open(p, "w", encoding="utf-8") as fh:
    json.dump({"max_years": 9}, fh)
os.utime(p, (time.time() + 5, time.time() + 5))
assert scoring_profile.active()["max_years"] == 9  # an edited file is read again
# A relative PROFILE is read from the repo folder, so this one file has to sit in the repo's profiles/ folder (its
# .local.json name is git-ignored, and it is removed at once); every other test profile lives in the temp folder.
rel = os.path.join(station.HOME, "profiles", "test-relative.local.json")
try:
    with open(rel, "w", encoding="utf-8") as fh:
        json.dump({"max_years": 7}, fh)
    os.environ["PROFILE"] = "profiles/test-relative.local.json"
    here = os.getcwd()
    os.chdir(tmp)  # relative to the repo folder, not to wherever Station was started from
    assert scoring_profile.active()["max_years"] == 7
finally:
    os.chdir(here)
    os.remove(rel)
def profile_error(prof=None, path=None):
    os.environ["PROFILE"] = path or profile_file(prof)
    try:
        scoring_profile.active()
    except ValueError as e:
        msg = str(e)
        assert os.environ["PROFILE"] in msg and "leave PROFILE empty" in msg, msg
        return msg
    raise AssertionError(f"no error for {prof or path}")
assert '"max_yeers"' in profile_error({"max_yeers": 3})  # a misspelt key is an error, not silently the default
assert '"max_years"' in profile_error({"max_years": "four"})
assert '"weights"' in profile_error({"weights": [0.35]})
assert '"weights.cv"' in profile_error({"weights": {"role": 0.5, "pay": 0.25, "location": 0.25}})
assert '"flags[0]"' in profile_error({"flags": [{"field": "x", "ask": "y", "disqualify": "a", "flag": "b"}]})  # not both
assert '"stacks[0]"' in profile_error({"stacks": [{"names": ["Go"]}]})  # nor neither
assert '"locations[0].citys"' in profile_error({"locations": [{"citys": ["x"], "score": 1, "says": "x"}]})
assert '"pay.rules[0].floor_on"' in profile_error({"pay": {"rules": [{"currency": "GBP", "floor_on": "top", "bands": []}]}})
assert '"pay.rules[0].bands[0].score"' in profile_error({"pay": {"rules": [{"currency": "GBP", "bands": [{"from": 0}]}]}})
assert '"wanted_titles"' in profile_error({"wanted_titles": ["(unclosed"]})  # caught at startup, not mid-collect
assert '"title_disqualifiers.patterns"' in profile_error({"title_disqualifiers": {"patterns": ["[a-"], "reason": "x"}})
assert '"always_pass"' in profile_error({"always_pass": ["Contoso", 3]})
assert '"stacks[0].names"' in profile_error({"stacks": [{"names": [None], "flag": "x"}]})
assert '"locations[0].says"' in profile_error({"locations": [{"score": 1, "says": "in {place}"}]})
assert '"pay.rules[0].floor_reason"' in profile_error({"pay": {"rules": [{"currency": "GBP", "floor_reason": "{salary:,",
                                                                          "bands": []}]}})
assert '"pay.rules[0].bands[0].note"' in profile_error({"pay": {"rules": [{"currency": "GBP", "bands": [
    {"from": 0, "score": 1, "note": "{country:,}"}]}]}})
assert '"pay.rules[0].floor_by_country"' in profile_error({"pay": {"rules": [{"currency": "EUR", "floor_by_country": {"Ireland": "high"},
                                                                              "bands": []}]}})
assert '"archetypes"' in profile_error({"archetypes": []})  # the model must have role types to choose from
assert "PROFILE" in profile_error(path=os.path.join(tmp, "missing.json")) and "exist" in profile_error(path=os.path.join(tmp, "missing.json"))
open(os.path.join(tmp, "broken.json"), "w").write("{not json")
assert "JSON" in profile_error(path=os.path.join(tmp, "broken.json"))
# null or [] turns a rule off
use_profile({"title_disqualifiers": None, "flags": [], "max_years": None, "ad_language": None})
s, v, why = station.score_job(job("Senior Data Analyst", "Berlin, Germany", "Wir suchen und die der mit für " * 30),
                              {**F, "no_sponsorship": True, "years_required": 20})
assert v == "PASS" and why.startswith("data analyst; Germany"), (s, v, why)
for off in ([], None):
    use_profile({"wanted_titles": off})
    assert station.wanted_title("Bid Writer")
use_profile({"pay": {"neutral": 0, "rules": []}})  # zero means the default neutral, 3.5
assert station.score_parts(job("Data Analyst", "London, United Kingdom"), F)["comp"] == 3.5
use_profile({"locations": []})  # no location rules: every place is neutral
assert station.score_parts(job("Data Analyst", "Lima, Peru"), F)["loc"] == 3.5
os.environ.pop("PROFILE")
# the default profile keeps today's finer rules
lon = job("Data Analyst", "London, United Kingdom")
assert station.score_parts(lon, {**F, "years_required": 4})["dq"] == [] and station.score_parts(lon, {**F, "years_required": 5})["dq"] == ["asks 5+ years"]
assert station.score_parts(lon, {**F, "fully_remote": True})["loc"] == 5.0 == station.score_parts(lon, {**F, "work_mode": "remote"})["loc"]
assert station.score_parts(lon, F)["loc"] == 3.25 and station.score_parts(job("Data Analyst", "Leeds, United Kingdom"), F)["loc"] == 4.75
p = station.score_parts(lon, {**F, "salary_per_year": 25000, "currency": "GBP"})
assert (p["comp"], p["notes"], p["score"]) == (2.0, ["salary £25,000 under £30k"], round(0.35 * 4.5 + 0.25 * 2 + 0.25 * 3.25 + 0.15 * 4 - 0.5, 2)), p
assert station.score_parts(job("Data Analyst", "Madrid, Spain"), {**F, "salary_per_year": 20000, "currency": "EUR"})["comp"] == 3.5  # no permit floor there
assert station.score_job(job("Data Analyst", "Berlin, Germany", "Wir suchen und die der mit für " * 30),
                         {**F, "needs_dutch_or_german": True})[2].count("needs Dutch/German") == 1  # flag and ad check: one reason
explain = lambda j, f, v="PASS": station.pre_explain({**j, "company": j.get("company", "Co"), "pre_verdict": v, "pre_score": 4.0,
                                                      "pre_facts": json.dumps(f)})
dx = explain(job("Data Analyst", "Madrid, Spain"), {**F, "salary_per_year": 30000, "currency": "EUR"})
assert "but no pay rule covers it here" in dx and "it checked for: no sponsorship, needs Dutch/German, security clearance" in dx, dx
for i, arch in enumerate(("data_analyst", "not_data")):  # an employer's pay for roles the profile rejects doesn't count
    c.execute("insert or replace into jobs(id, url, alert, seen_at, title, company, location, jd, pay, pre_facts) values(?,?,?,?,?,?,?,?,?,?)",
              (f"cp{i}", "u", "a", station.now(), "Data Analyst", "Paycheck Co", "London, United Kingdom", "x",
               json.dumps({"lo": 50000, "hi": 52000, "cur": "GBP", "per": "year"}), json.dumps({"archetype": arch})))
assert station.company_pay(c, {"id": "cpX", "company": "Paycheck Co", "location": "London, United Kingdom", "title": "Data Analyst",
                               "seniority": ""})["n"] == 1
c.execute("delete from jobs where id like 'cp%'")
low_pay = {"pre_reasons": "", "pre_facts": json.dumps({**F, "salary_per_year": 25000, "currency": "GBP"}), "company": "Co", **lon}
assert station.fail_reasons(low_pay) == ["salary £25,000 under £30k"]  # the fail chart counts notes as well as disqualifiers

# --- scoring profiles: wanted titles
# Today's ROLE_TITLE on these titles, copied before the constant was removed; the default profile must agree.
ROLE_TITLE_SAID = {"Data Scientist": True, "Senior Data Analyst": True, "Analytics Engineer": True,
    "Machine Learning Engineer": True, "ML Ops Engineer": True, "AI Engineer": True, "AI Scientist": True,
    "Applied Scientist": True, "Research Scientist": True, "Business Intelligence Developer": True, "BI Analyst": True,
    "Insights Analyst": True, "Insight Analyst": True, "Quantitative Analyst": True, "Quantitative Researcher": True,
    "Decision Scientist": True, "Data Engineer": True, "Backend Engineer": False, "Software Engineer": False,
    "Sales Executive": False, "HTML Developer": False, "Mail Clerk": False, "Product Analyst": False,
    "Big data engineer": True, "Metadata Engineer": False, "AIML Engineer": False, "Head of Analytics": True,
    "Bid Writer": False, "Data Entry Clerk": False, "Staff Data Scientist (ML)": True, "Chief Data Officer": False,
    "XML Developer": False}
assert {t: station.wanted_title(t) for t in ROLE_TITLE_SAID} == ROLE_TITLE_SAID

# --- scoring profiles: example backend profile (made-up companies; senior backend roles in two cities, or Germany
# with sponsorship)
EXAMPLE = {
    "about": "Example: senior backend roles, hybrid in two cities, or Germany with visa sponsorship.",
    "wanted_titles": [r"\b(backend|back-end|platform|software) (engineer|developer)", r"\bsde\b"],
    "archetypes": [
        {"id": "backend", "label": "backend engineer", "score": 4.5},
        {"id": "platform", "label": "platform engineer", "hint": "incl. infrastructure", "score": 4.5},
        {"id": "other_software", "label": "software engineer", "hint": "other software engineering", "score": 3.0},
        {"id": "not_engineering", "label": "non-engineering", "score": 1.0, "disqualify": "not an engineering role"}],
    "title_disqualifiers": {"patterns": [r"\b(engineering manager|director|head of|vp)\b"], "reason": "manager title"},
    "max_years": 12,
    "locations": [
        {"country": "United Kingdom", "mode": "remote", "score": 5.0, "says": "remote in the UK"},
        {"cities": ["Manchester", "Edinburgh"], "mode": "hybrid", "score": 5.0, "says": "hybrid in a target city"},
        {"cities": ["Manchester", "Edinburgh"], "mode": "onsite", "score": 3.5, "says": "on-site in a target city",
         "flag": "on-site"},
        {"cities": ["Manchester", "Edinburgh"], "mode": "not stated", "score": 4.0, "says": "in a target city",
         "flag": "work mode not stated"},
        {"country": "United Kingdom", "score": 2.5, "says": "elsewhere in the UK", "flag": "another city"},
        {"country": "Germany", "sponsored": True, "score": 4.0, "says": "in Germany, with visa sponsorship"},
        {"score": 1.0, "says": "in {country}, without sponsorship or outside your target countries"}],
    "pay": {"neutral": 3.5, "rules": [{"currency": "GBP", "floor": 60000, "floor_on": "highest",
                                       "floor_reason": "pay tops out at £{salary_max:,}, under £{floor:,}",
                                       "bands": [{"from": 0, "score": 3.5}, {"from": 60000, "score": 4.5}]}]},
    "stacks": [{"names": ["Java", "Spring", "Spring Boot"], "disqualify": "Java/Spring stack"},
               {"names": ["Go"], "flag": "Go as the main language"}],
    "flags": [{"field": "manages_people", "ask": "true if the role manages a team of people", "flag": "manages people"},
              {"field": "needs_shipped_app", "ask": "true if a shipped App Store or Play Store app is required",
               "disqualify": "needs a shipped mobile app"}],
    "ad_language": None,
    "always_pass": ["Northwind Traders"]}
use_profile(EXAMPLE)
assert scoring_profile.active()["weights"] == DEFAULT["weights"]  # not set: the default's
EF = {**F, "archetype": "backend", "years_required": 6, "work_mode": "hybrid", "manages_people": False,
      "needs_shipped_app": False, "primary_stack": ["Python"], "sponsors_visa": False, "pay_text": ""}
MAN = "Manchester, England, United Kingdom"
ejob = lambda title, loc=MAN, company="Contoso": {"title": title, "location": loc, "jd": "English text", "company": company}
s, v, why = station.score_job(ejob("Senior Backend Engineer"), EF)
assert (s, v) == (4.3, "PASS") and why == "backend; United Kingdom; CV match 4/5", (s, v, why)
s, v, why = station.score_job(ejob("Senior Backend Engineer"), {**EF, "work_mode": "onsite"})
assert v == "PASS" and why.startswith("on-site; backend"), (s, v, why)
p = station.score_parts(ejob("Backend Engineer", "Edinburgh, Scotland, United Kingdom"), {**EF, "work_mode": "not stated"})
assert p["loc"] == 4.0 and p["flags"] == ["work mode not stated"] and p["verdict"] == "PASS", p
older = {k: v for k, v in EF.items() if k != "work_mode"}  # facts read before work_mode: fully_remote False
p = station.score_parts(ejob("Backend Engineer", "Edinburgh, Scotland, United Kingdom"), older)
assert (p["loc"], p["flags"]) == (4.0, ["work mode not stated"]), p
s, v, why = station.score_job(ejob("Engineering Manager, Payments"), EF)
assert v == "FAIL" and s <= 2.5 and why.startswith("manager title;"), (s, v, why)
s, v, why = station.score_job(ejob("Senior Backend Engineer"), {**EF, "primary_stack": ["spring boot", "Kotlin"]})
assert v == "FAIL" and s <= 2.5 and why.startswith("Java/Spring stack;"), (s, v, why)
s, v, why = station.score_job(ejob("Senior Backend Engineer"), {**EF, "primary_stack": ["Go"], "manages_people": True})
assert v == "PASS" and why.startswith("manages people; Go as the main language;"), why  # flags never cost points
assert station.score_job(ejob("Senior Backend Engineer"), {**EF, "needs_shipped_app": True})[1] == "FAIL"
assert station.score_job(ejob("Senior Backend Engineer"), {**EF, "archetype": "not_engineering"})[2].startswith("not an engineering role")
assert station.score_job(ejob("Senior Backend Engineer"), {**EF, "years_required": 13})[2].startswith("asks 13+ years")
BER = "Berlin, Germany"
assert station.score_parts(ejob("Backend Engineer", BER), {**EF, "sponsors_visa": True})["loc"] == 4.0
assert station.score_parts(ejob("Backend Engineer", BER), EF)["loc"] == 1.0
assert station.score_parts(ejob("Backend Engineer", "London, United Kingdom"), EF)["flags"] == ["another city"]
# pay: a floor on the top of the range, bands from the bottom, in any currency
pay = lambda lo, hi: station.score_parts(ejob("Backend Engineer"), {**EF, "salary_per_year": lo, "salary_max": hi,
                                                                     "currency": "GBP" if lo else "none"})
p = pay(40000, 55000)
assert p["dq"] == ["pay tops out at £55,000, under £60,000"] and p["verdict"] == "FAIL", p
assert (pay(50000, 70000)["comp"], pay(50000, 70000)["dq"]) == (3.5, [])  # the range crosses the floor
assert (pay(60000, 80000)["comp"], pay(60000, 80000)["dq"]) == (4.5, [])  # starts at the floor
assert (pay(0, 0)["comp"], pay(0, 0)["pay_currency"]) == (3.5, None)  # no stated pay: neutral
assert pay(55000, 55000)["dq"] and pay(65000, 65000)["comp"] == 4.5  # a single figure is both ends
assert pay(70000, 70000)["comp"] == 4.5 and not pay(70000, 70000)["dq"]  # "up to £70,000": both ends are 70,000
assert station.score_parts(ejob("Backend Engineer"), {**EF, "salary_per_year": 40000, "currency": "GBP"})["dq"]  # no salary_max yet
lowest = {**EXAMPLE, "pay": {"rules": [{**EXAMPLE["pay"]["rules"][0], "floor_on": "lowest"}]}}
use_profile(lowest)
assert pay(50000, 70000)["dq"] and not pay(60000, 70000)["dq"]  # floor_on "lowest" checks the bottom
use_profile(EXAMPLE)
# always pass: no years, pay floor or location drag, but titles, stacks and other disqualifiers still count
NW = lambda title="Senior Backend Engineer": ejob(title, "Lyon, France", "Northwind Traders Ltd")
low = {**EF, "years_required": 15, "salary_per_year": 30000, "salary_max": 40000, "currency": "GBP"}
p = station.score_parts(NW(), low)
assert p["dq"] == [] and p["verdict"] == "PASS" and p["score"] == 3.5 and p["loc"] == 1.0, p
assert station.score_parts(ejob("Senior Backend Engineer", "Lyon, France"), low)["verdict"] == "FAIL"  # not on the list
assert station.score_parts(NW("Engineering Manager"), low)["verdict"] == "FAIL"
p = station.score_parts(NW(), {**low, "primary_stack": ["Java"]})
assert p["dq"] == ["Java/Spring stack"] and p["score"] <= 2.5, p
assert station.score_parts(NW(), {**low, "needs_shipped_app": True})["verdict"] == "FAIL"
assert station.score_parts(NW(), {**EF, "cv_match": 5, "salary_per_year": 70000, "salary_max": 90000,
                                  "currency": "GBP"})["score"] > 3.5  # a better score is kept, not lowered to 3.5

# --- scoring profiles: facts
names = lambda prof: set(scoring_profile.facts_schema(prof)["properties"])
assert names(DEFAULT) == {"archetype", "years_required", "no_sponsorship", "needs_dutch_or_german", "security_clearance",
                          "work_mode", "high_travel", "pay_text", "cv_match", "missing_tools"}
EXP = scoring_profile.active()
assert names(EXP) == {"archetype", "years_required", "manages_people", "needs_shipped_app", "work_mode", "high_travel",
                      "pay_text", "primary_stack", "sponsors_visa", "cv_match", "missing_tools"}
assert set(scoring_profile.facts_schema(EXP)["required"]) == names(EXP)
assert scoring_profile.facts_schema(EXP)["properties"]["archetype"]["enum"] == ["backend", "platform", "other_software", "not_engineering"]
for prof in (DEFAULT, EXP):
    text = scoring_profile.facts_prompt(prof)
    assert len(text.split("{candidate}")[0]) + len(text.split("{candidate}")[1]) <= 2400, len(text)
    assert all(a["id"] in text for a in prof["archetypes"]) and all(fl["ask"] in text.replace("\n  ", " ") for fl in prof["flags"])
assert "primary_stack" not in scoring_profile.facts_prompt(DEFAULT) and "sponsors_visa" not in scoring_profile.facts_prompt(DEFAULT)
assert "Dutch" not in scoring_profile.facts_prompt(EXP) and "German" not in scoring_profile.facts_prompt(EXP)
assert "incl. infrastructure" in scoring_profile.facts_prompt(EXP)

# --- scoring profiles: the example profile through the model run, the page and the charts
EX_ASKED, EX_ANS = [], {"Senior Backend Engineer": EF, "Backend Engineer": {**EF, "pay_text": "£75,000"},
                        "Platform Engineer": {**EF, "archetype": "platform", "pay_text": "£95,000", "primary_stack": ["Java"]},
                        "Mystery Role": {**F}}
class ExampleModel(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        title = body["messages"][1]["content"].split("\n")[0][7:]
        EX_ASKED.append((title, body))
        out = {"choices": [{"message": {"content": json.dumps(EX_ANS.get(title, {**EF, "archetype": "other_software"}))}}]}
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(out).encode())
    def log_message(self, *a): pass
exm, llm_before = ThreadingHTTPServer(("127.0.0.1", 0), ExampleModel), os.environ.get("LLM_URL")
threading.Thread(target=exm.serve_forever, daemon=True).start()
os.environ["LLM_URL"] = f"http://127.0.0.1:{exm.server_port}/v1/chat/completions"
EXJOBS = (("ex1", "Senior Backend Engineer", "Contoso", "We build APIs. Up to £50,000 a year."),
          ("ex2", "Engineering Manager", "Northwind Traders", "Lead the team."),
          ("ex3", "Backend Engineer", "Contoso", "Relocation support and a salary of £75,000."),
          ("ex4", "Platform Engineer", "Contoso", "Great team."))
for jid, title, company, jd in EXJOBS:
    c.execute("insert or replace into jobs(id, url, alert, seen_at, title, company, location, jd, fetched_at) "
              "values(?,?,?,?,?,?,?,?,1)", (jid, "u", "a", station.now(), title, company, MAN, jd))
station.pre_evaluate(c)
ex = {r["id"]: r for r in c.execute("select * from jobs where id like 'ex%'")}
assert "Engineering Manager" not in [t for t, _ in EX_ASKED]  # the title rule fails it without the model
assert (ex["ex2"]["pre_verdict"], ex["ex2"]["pre_score"], ex["ex2"]["pre_reasons"]) == ("FAIL", 2.0, "manager title")
asked = dict(EX_ASKED)["Senior Backend Engineer"]
assert asked["max_tokens"] == 300 and "primary_stack" in asked["response_format"]["json_schema"]["schema"]["properties"]
assert "not_engineering" in asked["messages"][0]["content"] and "{candidate}" not in asked["messages"][0]["content"]
assert ex["ex1"]["pre_verdict"] == "FAIL" and "under £60,000" in ex["ex1"]["pre_reasons"]  # the ad's own "up to" pay
f1 = json.loads(ex["ex1"]["pre_facts"])
assert (f1["salary_per_year"], f1["salary_max"], f1["currency"]) == (50000, 50000, "GBP"), f1
f3 = json.loads(ex["ex3"]["pre_facts"])  # the code skips a figure after "relocation"; the model's pay_text is in the ad
assert (f3["salary_per_year"], f3["salary_max"], f3["currency"]) == (75000, 75000, "GBP") and ex["ex3"]["pre_verdict"] == "PASS", f3
f4 = json.loads(ex["ex4"]["pre_facts"])  # the model's £95,000 isn't in the ad: not used
assert (f4["salary_per_year"], f4["currency"]) == (0, "none"), f4
assert f4["primary_stack"] == [] and ex["ex4"]["pre_verdict"] == "PASS"  # "Java" isn't in the ad: no stack disqualifier
assert station.llm_facts({"title": "Mystery Role", "company": "x", "location": MAN, "seniority": "", "jd": ""}) is None  # not a profile type
exm.shutdown(); exm.server_close()
os.environ["LLM_URL"] = llm_before or ""
d_ex = station.job_detail(c, "ex1") + station.job_detail(c, "ex2") + station.job_detail(c, "ex3")
assert "data/ML" not in d_ex and "Dutch" not in d_ex and "backend engineer role, one of your target role types" in d_ex
assert "manager roles" in d_ex and "under £60,000" in d_ex and "class=parts" in d_ex
assert "The ad states £75,000 a year, scored 4.5/5 for pay (25%)." in d_ex
assert "Worth checking: on-site." in explain(ejob("Backend Engineer"), {**EF, "work_mode": "onsite"})
assert "a related role, not one of your targets" in explain(ejob("Backend Engineer"), {**EF, "archetype": "other_software"})
assert "non-engineering role, not an engineering role" in explain(ejob("Backend Engineer"), {**EF, "archetype": "not_engineering"})
assert "£50,000 to £70,000 a year" in explain(ejob("Backend Engineer"), {**EF, "salary_per_year": 50000, "salary_max": 70000, "currency": "GBP"})
assert "Northwind Traders Ltd is on your always-pass list" in explain(NW(), low)
class TrendAsked(Exception): pass
def trend_for(c, j, what):
    raise TrendAsked(what)
with um.patch.object(station, "adzuna_trend", trend_for):
    try:
        station.estimate_salary(c, {"pre_facts": json.dumps({"archetype": "unknown"})})
        raise AssertionError("the pay trend was never looked up")
    except TrendAsked as e:
        assert e.args[0] == "backend engineer"  # the profile's first role type when the facts name none it knows
tr = station.trends_section(c)
assert "data/ML" not in tr and "Dutch" not in tr and "backend engineer" in tr and "manager title" in tr
assert "under £60,000" in tr  # the fail-reason chart is worked out under the profile in use
# facts read under another profile say so instead of breaking the page
c.execute("update jobs set pre_verdict='PASS', pre_score=4.0, pre_facts=? where id='ex4'", (json.dumps(F),))
assert station.OTHER_PROFILE in station.job_detail(c, "ex4") and station.fail_reasons(c.execute("select * from jobs where id='ex4'").fetchone()) == []
# board finds keep only the profile's titles
c.execute("delete from jobs where id like 'ex%'")
src = {"name": "ExampleBoard"}
board = [{"id": f"exb{i}", "url": "u", "title": t, "company": "Contoso", "location": MAN, "posted_at": station.now(),
          "seniority": "", "jd": "x"} for i, t in enumerate(("Senior Backend Engineer", "Data Analyst"))]
assert station.store_found(c, src, board) == 1 and c.execute("select title from jobs where id='exb0'").fetchone()[0] == "Senior Backend Engineer"
assert not c.execute("select 1 from jobs where id='exb1'").fetchone()
os.environ.pop("PROFILE")
assert station.role_label("backend") is None and station.role_label("data_analyst") == "data analyst"
c.execute("delete from jobs where id like 'ex%'")

# --- Indian pay
for text, cur, want in (("25-40 Lacs PA", "INR", (2500000, 4000000)), ("₹ 30–45 LPA", "INR", (3000000, 4500000)),
                        ("Salary: INR 40,00,000", "INR", (4000000, None)), ("40L-60L", "INR", (4000000, 6000000)),
                        ("up to 45 LPA", "INR", (None, 4500000)), ("CTC: Rs. 12,00,000 - 18,00,000", "INR", (1200000, 1800000)),
                        ("LPA: 25 - 30", "INR", (2500000, 3000000)), ("Pay 6.5 lakhs per annum", "GBP", (650000, None)),
                        ("Package ₹1500000", "INR", (1500000, None)), ("Rs. 12,00,000 p.a.", "INR", (1200000, None)),
                        ("CTC: 45 lakh", "INR", (4500000, None)), ("Rs 18 lakh per year", "INR", (1800000, None)),
                        ("INR 40,00,000 per year", "INR", (4000000, None)), ("18 lakh annually", "INR", (1800000, None)),
                        ("₹40,00,000/yr", "INR", (4000000, None)), ("Benefits: salary 20-30 LPA, health cover", "INR", (2000000, 3000000))):
    p = station.inr_pay(text, cur)
    assert p and (p["lo"], p["hi"], p["cur"], p["per"]) == (*want, "INR", "year"), (text, p)
    assert station.stated_pay(text, cur) == p, text  # the salary step and the quick score read it too
for text, cur in (("Carry 40 L of water", "GBP"), ("40L-60L", "GBP"), ("a bonus of 5 lakh", "INR"),
                  ("We have 40,000 customers", "INR"), ("Rs. 500 voucher", "INR"), ("30-45 lakh raised in funding", "INR"),
                  ("1 lakh downloads", "INR"), ("We serve 50 lakh merchants", "INR"), ("Join 10 lakh users", "INR"),
                  ("20 lakh+ downloads", "INR"), ("Insurance cover of 5 lakhs", "INR"), ("INR 40,00,000", "INR"),
                  ("We processed INR 50,00,000 in transactions", "INR"), ("Up to 45 lakh users", "INR"),
                  ("Pay is discussed later. We serve 50 lakh merchants", "INR"),
                  # a pay word elsewhere in the sentence doesn't make a count or an insurance cover into pay
                  ("Salary is competitive and we serve 50 lakh merchants", "INR"),
                  ("Salary best in industry, we serve 50 lakh merchants", "INR"),
                  ("Competitive pay and insurance cover of 5 lakhs for family", "INR"),
                  ("Package includes health cover of 5 lakhs", "INR"),
                  ("We built Google Pay features used by 50 lakh merchants", "INR"),
                  ("Our pay platform serves 10 lakh users", "INR"),
                  ("Benefits: competitive salary, ESOPs, health insurance cover of 5 lakhs", "INR"),
                  ("Pay includes medical cover 5 lakh", "INR"),
                  ("Salary best in industry, rated by 5 lakh reviewers", "INR"),  # the cue sits in another clause
                  ("Salary is competitive and rated by 5 lakh reviewers", "INR")):  # a lone figure needs a pay word
    assert station.inr_pay(text, cur) is None and station.stated_pay(text, cur) is None, text
assert station.inr_pay("₹ 10–8 LPA", "INR") is None  # a range the wrong way round is not pay
assert station.inr_pay("Earn 20 LPA; senior band 30-45 LPA", "INR")["lo"] == 3000000  # a range beats a single figure
assert station.inr_pay("Serving 10 lakh merchants. CTC: 45 lakh", "INR")["lo"] == 4500000  # the cued figure, not the first
c.execute("insert or replace into jobs(id, url, alert, seen_at, title, company, location, jd) values('inr1','u','a',?,?,?,?,?)",
          (station.now(), "Backend Engineer", "Contoso", "Mumbai, Maharashtra, India", "CTC 40L-60L, hybrid."))
r = c.execute("select * from jobs where id='inr1'").fetchone()
assert station.job_pay(c, r)["hi"] == 6000000 and json.loads(c.execute("select pay from jobs where id='inr1'").fetchone()[0])["lo"] == 4000000
c.execute("update jobs set jd='No pay stated.' where id='inr1'")
assert station.job_pay(c, c.execute("select * from jobs where id='inr1'").fetchone())["lo"] == 4000000  # cached per job
c.execute("delete from jobs where id='inr1'")

# --- rescore: jobs nobody has acted on are judged again under the current profile
import contextlib, io as _io
main_db = station.DB
station.DB = os.path.join(tmp, "rescore.db")
rc = station.db()
JOBS = {"applied": {"applied_at": 1, "co_status": "scored"}, "cv": {"go_status": "requested", "co_status": "scored"},
        "closed": {"closed_at": 1, "co_status": "queued"}, "queued": {"co_status": "queued"},
        "scored": {"co_status": "scored", "co_score": 4.2, "co_verdict": "PASS"}, "unjudged": {"pre_verdict": None}}
for jid, cols in JOBS.items():
    rc.execute("insert into jobs(id, url, alert, seen_at, pre_score, pre_verdict, pre_reasons, pre_facts, pay) "
               "values(?,?,?,?,?,?,?,?,?)", (jid, "u", "a", 1, 4.0, "PASS", "fits", json.dumps(F), "{}" if jid != "applied" else '{"lo": 1}'))
    for k, v in cols.items():
        rc.execute(f"update jobs set {k}=? where id=?", (v, jid))
station.meta(rc, "calib", {"at": 5, "live": {"table": [], "cities": []}})
pre = lambda jid: tuple(rc.execute("select pre_score, pre_verdict, pre_reasons, pre_facts from jobs where id=?", (jid,)).fetchone())
assert station.rescore(rc) == 2
assert pre("queued") == pre("scored") == (None, None, None, None)
assert all(pre(j)[1] == "PASS" for j in ("applied", "cv", "closed"))  # applied, CV and closed jobs keep their verdict
co = {r[0]: tuple(r[1:]) for r in rc.execute("select id, co_status, co_score, co_verdict from jobs")}
assert co["queued"] == (None, None, None) and co["scored"] == ("scored", 4.2, "PASS") and co["closed"][0] == "queued"
assert [r[0] for r in rc.execute("select id from jobs where pay='{}'")] == [] and rc.execute("select pay from jobs where id='applied'").fetchone()[0] == '{"lo": 1}'
assert station.meta(rc, "calib") == {"at": 5, "live": None}
out = _io.StringIO()
with um.patch.object(station, "load_env", lambda: None), um.patch.object(station.sys, "argv", ["station.py", "rescore"]), \
        contextlib.redirect_stdout(out):
    station.main()
assert out.getvalue() == f"reset 0 jobs; they are judged again with {scoring_profile.DEFAULT_PATH} as the model gets to them\n", out.getvalue()
rc.execute("update jobs set pre_verdict='PASS', co_status='queued' where id='queued'")
os.environ["PROFILE"] = os.path.join(tmp, "nope.json")
def started(*a):
    raise AssertionError("started with a missing profile")
for cmd in ("rescore", "collect", "serve"):  # a broken profile stops at startup with its fix
    with um.patch.object(station, "load_env", lambda: None), um.patch.object(station.sys, "argv", ["station.py", cmd]), \
            um.patch.object(station, "serve", started), um.patch.object(station, "collect", started):
        try:
            station.main()
            raise AssertionError(f"{cmd} didn't stop")
        except SystemExit as e:
            assert "nope.json" in str(e) and "leave PROFILE empty" in str(e), e
assert pre("queued")[1] == "PASS"  # nothing was reset
os.environ.pop("PROFILE")
rc.close()
station.DB = main_db
# --- PC worker: career-ops' own pipeline, only this run's files, and no letter means not done
os.environ.update(STATION_URL="http://x", WORKER_TOKEN="t0ken", CLAUDE_OFF="", CV_BUILDER="")
import worker
import io
with um.patch.object(worker.time, "sleep"), um.patch.object(worker.urllib.request, "urlopen") as uo:
    uo.side_effect = [urllib.error.URLError("refused"), io.StringIO('{"ok": 1}')]  # the server restarts mid-run
    assert worker.api("/api/go", {}) == {"ok": 1} and uo.call_count == 2
    uo.reset_mock(); uo.side_effect = urllib.error.HTTPError("", 401, "", {}, None)
    try:
        worker.api("/api/go", {})
        raise AssertionError("a refusal must be reported")
    except urllib.error.HTTPError:
        assert uo.call_count == 1
worker.CO = os.path.join(tmp, "co")
for d in ("output", "reports"):
    os.makedirs(os.path.join(worker.CO, d))
def made(name, ago=0):
    p = os.path.join(worker.CO, name)
    open(p, "wb").write(b"%PDF")
    os.utime(p, (time.time() - ago,) * 2)
sent, asked, letter = [], [], [True]
def career_ops(prompt, extra, timeout, watch=None):
    asked.append(prompt)
    if not prompt.startswith("/career-ops cover"):
        made("reports/001-acme.md"); made("output/cv-acme.pdf")
    elif letter[0]:
        made("output/001-acme-cover.pdf")
    return True, ""
worker.api = lambda path, data=None, raw=None: sent.append((path, data))
worker.claude, worker.pdf_problems, worker.METER.spent = career_ops, lambda p, cover: [], lambda *a: 0.5
made("output/older-job.pdf", 60)
jobn = {"id": "1", "url": "https://x/1", "company": "Acme", "title": "Data Scientist", "location": "", "seniority": "",
        "emp_type": "", "posted": "", "applicants": "", "jd": "x"}
during = []
with um.patch.object(worker, "go", lambda j: during.append(worker.WRITING[0])):
    worker.make_cv(jobn)
assert during == ["1"] and worker.WRITING == [None]
# Stop ends the run with everything it started, and only in the thread making the CV
import subprocess, sys
pids = os.path.join(tmp, "pid")
nest = [sys.executable, "-c", f"import subprocess,sys;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"open({pids!r},'w').write(str(p.pid));p.wait()"]
def tell(path, data=None, raw=None):
    sent.append((path, data))
    if data["status"] == "alive" and os.path.exists(pids):
        raise worker.Stopped
def gone(pid):
    if os.name != "nt":
        return True
    return str(pid) not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
with um.patch.object(worker, "api", tell), um.patch.object(worker, "go", lambda j: worker.run(nest, "", 60)):
    t0 = time.time()
    worker.make_cv(jobn)
assert time.time() - t0 < 45 and gone(open(pids).read()), "the inner process must end too"
assert sent[-1][1] == {"id": "1", "status": "stopped", "usd": .5} and worker.MINE.job is None, sent[-1]
with um.patch.object(worker, "api", tell):
    assert worker.run([sys.executable, "-c", "import time;time.sleep(6);print('scored')"], "", 60) == (True, "scored\n")
worker.go(jobn)
assert sent[-1][1]["status"] == "done" and sent[-1][1]["usd"] == 0.5, sent[-1]
assert sorted(sent[-1][1]["files"]) == ["001-acme-cover.pdf", "cv-acme.pdf"] and asked[1].startswith("/career-ops cover 001-acme")
os.remove(os.path.join(worker.CO, "output", "001-acme-cover.pdf"))
letter[0] = False
worker.go(jobn)
assert sent[-1][1]["status"] == "error" and sent[-1][1]["files"] == ["cv-acme.pdf"], sent[-1]
worker.METER.spent, n = lambda *a: worker.CV_LIMIT - .5, len(asked)  # no room left for a letter: it isn't started
worker.go(jobn)
assert len(asked) == n + 1 and "limit" in sent[-1][1]["note"], sent[-1]
print("all checks passed")
