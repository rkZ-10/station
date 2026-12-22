# Station

[![Tests](https://github.com/mmhfn1/station/actions/workflows/tests.yml/badge.svg)](https://github.com/mmhfn1/station/actions/workflows/tests.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

**A self-hosted job-search assistant.** Station finds new roles as soon as they're posted and judges each one
against your profile with a small local model. It suggests a salary to ask for, writes a tailored CV and cover
letter on request, and follows your applications through your inbox until you hear back.

It runs on hardware you already own: a spare Android phone, your PC, or both. Your data stays in one SQLite file
on your own machine.

**Website:** https://mmhfn1.github.io/station

---

## Contents

- [What you get](#what-you-get)
- [How a job moves through Station](#how-a-job-moves-through-station)
- [Choose a setup](#choose-a-setup)
- [Setup A: everything on one PC](#setup-a-everything-on-one-pc)
- [Setup B: an always-on phone plus your PC](#setup-b-an-always-on-phone-plus-your-pc)
- [Connect career-ops (CV writing)](#connect-career-ops-cv-writing)
- [Gmail without an app password](#gmail-without-an-app-password)
- [Optional extras](#optional-extras)
- [Check that it all works](#check-that-it-all-works)
- [Making it yours](#making-it-yours)
- [Security and privacy](#security-and-privacy)
- [Troubleshooting](#troubleshooting)
- [Reference](#reference)
- [Credits and sources](#credits-and-sources)

---

## What you get

**Jobs.** New postings, sorted into buckets:

- Strong match
- Applied
- Rejected
- CV ready, including CVs queued or being written
- Closed
- Borderline, weak or waiting, kept out of the way

Each job shows:

- two scores: a fast local one and a stronger one from career-ops
- a salary expectation, with the evidence behind it
- a ready-made answer to "what are your salary expectations?"
- buttons to create the CV and cover letter, mark the job as applied or close it

You can search every bucket at once by company, role or city.

**Server.** Live health of the machine Station runs on:

- CPU per core, temperatures, memory, battery and storage
- the local model's speed and failures, and what it's working on right now
- how well its early scores agree with career-ops
- tokens used by the local model and by Claude, and what each CV run cost
- when each job source last succeeded

A **morning brief** written by the local model arrives as a push notification at 08:00.

---

## How a job moves through Station

1. **Found.** Station reads LinkedIn job-alert emails from Gmail. It also checks company job boards and LinkedIn
   searches every few minutes, so roles show up before the alert emails do. A fresh find that passes
   pre-evaluation sends you a push with the link.
2. **Read.** It fetches the full posting and checks that the employer is still accepting applications.
3. **Pre-evaluated.** The local model pulls out facts from the ad: role type, years asked for, visa sponsorship,
   location, pay and required skills. Plain code then turns those facts into a 1–5 score, using the rules in
   your scoring profile (see [Make the scoring yours](#make-the-scoring-yours)). The model never sets the score
   itself.
4. **Scored.** Jobs that pass go to career-ops on your PC for a second, stronger opinion.
5. **Priced.** Code reads any pay stated in the ad. Station then combines it with the same employer's other
   ads, Adzuna market data for the same level and place, and the pay trend. The model only picks where in that
   range you sit, and every number it writes is checked against the evidence.
6. **Applied.** Click *Create CV + cover letter* and your PC runs career-ops' full pipeline, then uploads the
   PDFs. Flip *Applied* once you've sent them. Station then reads replies from that company and tracks where the
   application stands: waiting, interviewing (with a count of rounds), rejected, offer, or no response after 30
   days.

Every night Station compares its early scores with career-ops' verdicts and learns small corrections for place,
role and source. A correction goes live only if it agrees with career-ops more often than no correction does.

---

## Choose a setup

| | **A. One PC** | **B. Phone + PC** |
|---|---|---|
| Good for | Trying it out, or a PC that's on most of the day | Finding jobs around the clock |
| Runs | Everything on your Windows, macOS or Linux machine | Station and the model on a spare Android phone; career-ops on the PC |
| Finds jobs | While the PC is on | All the time |
| Extra software | None | Termux and Tailscale |
| Time to set up | About 30 minutes | About 1–2 hours |

Both need the same accounts:

| Service | What for | Cost |
|---|---|---|
| Gmail with an [app password](https://myaccount.google.com/apppasswords), or a [read-only sign-in](#gmail-without-an-app-password) | Job alerts and application replies | Free (app passwords need 2-Step Verification) |
| [Claude Code](https://docs.anthropic.com/en/docs/claude-code) | career-ops scoring and CV writing | A Claude subscription or API key |
| [Adzuna API](https://developer.adzuna.com) | Salary market data (optional) | Free developer keys |
| [ntfy](https://ntfy.sh) | Push notifications (optional) | Free |

Station itself uses only Python's standard library, so there is nothing to `pip install`.

---

## Setup A: everything on one PC

### A1. Install the tools

- **Python 3.12 or newer** from [python.org](https://www.python.org/downloads/). On Windows, tick *Add to PATH*.
- **llama.cpp**, which runs the local model:
  - Windows: `winget install ggml.llamacpp`
  - macOS: `brew install llama.cpp`
  - Linux: see [llama.cpp's install guide](https://github.com/ggml-org/llama.cpp#quick-start)
- **Git**, to download Station.

### A2. Get Station and the model

```
git clone https://github.com/mmhfn1/station.git
cd station
```

Download the model (about 2.8 GB) into a `models` folder next to `station`:
[gemma-4-E2B-it-Q4_0.gguf](https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/main/gemma-4-E2B-it-Q4_0.gguf).

Start it in its own terminal and leave it running:

```
llama-server -m ../models/gemma-4-E2B-it-Q4_0.gguf --host 127.0.0.1 --port 8087 -c 4096 -np 1 --metrics --reasoning off
```

✅ **Check:** http://127.0.0.1:8087/health shows `{"status":"ok"}`.

### A3. Configure

Copy `.env.example` to `.env` and open it. Set:

| Key | Set it to |
|---|---|
| `STATION_HOST` | `127.0.0.1` (only this PC can open the dashboard) |
| `WORKER_TOKEN` | Any long random string, e.g. the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `GMAIL_ACCOUNTS` | `you@gmail.com:your app password` (several accounts: comma-separated) |
| `GMAIL_AUTH` | Leave empty or `imap` to use app passwords. `oauth` reads Gmail through a [read-only sign-in](#gmail-without-an-app-password) instead, and `GMAIL_ACCOUNTS` is then ignored. |
| `GOOGLE_CLIENT_FILE` | Only with `GMAIL_AUTH=oauth`: the Desktop app client JSON from Google Cloud. Default `google_client.json` next to `station.py`. |
| `CANDIDATE` | One line about you: level, degree, main skills, and whether you need visa sponsorship |
| `HOME_CITIES` | Cities you could commute to |
| `STATION_URL` | `http://127.0.0.1:8085` |

### A4. Run it

```
python test_station.py
python station.py serve
```

The first command should end with `all checks passed`. The second starts Station, so leave it running.

✅ **Check:** http://127.0.0.1:8085 opens, and the Jobs page starts filling within a few minutes.

To start Station automatically, add `pythonw station.py serve` (Windows) or `python3 station.py serve` (macOS,
Linux) to your login items. Do the same for the `llama-server` command. Add a daily 08:00 task running
`python station.py digest` if you want the morning brief pushed to your phone.

Then [connect career-ops](#connect-career-ops-cv-writing).

---

## Setup B: an always-on phone plus your PC

The phone runs Station and the model day and night. The PC joins when it's on, for career-ops. The two talk over
[Tailscale](https://tailscale.com), a free private network, so nothing is exposed to the internet.

### B1. Private network

1. Install Tailscale on the phone ([Play Store](https://play.google.com/store/apps/details?id=com.tailscale.ipn))
   and on the PC ([download](https://tailscale.com/download)). Sign in to the same account on both.
2. Note the phone's Tailscale address. It starts with `100.`. The rest of this guide calls it `PHONE_IP`.
3. In the Tailscale admin console, turn off **key expiry** for the phone.

✅ **Check:** `ping PHONE_IP` from the PC gets replies.

### B2. Termux

Install **Termux**, **Termux:Boot** and **Termux:API** from [F-Droid](https://f-droid.org/packages/com.termux/).
The Play Store builds are outdated, and all three apps must come from the same source. Open Termux:Boot once.
In Android settings, set Termux's battery use to *Unrestricted*, or Android will stop the server.

In Termux:

```sh
pkg update && pkg upgrade
pkg install python git llama-cpp cronie openssh termux-api
git clone https://github.com/mmhfn1/station.git ~/station
cd ~/station && cp .env.example .env && nano .env
```

Fill in `.env` as in [step A3](#a3-configure), but set `STATION_HOST` to `PHONE_IP`.

### B3. The model

```sh
mkdir -p ~/models
curl -L -o ~/models/gemma-4-E2B-it-Q4_0.gguf \
  https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/main/gemma-4-E2B-it-Q4_0.gguf
```

Create `~/models/run.sh`, which restarts the model if it ever stops:

```sh
#!/data/data/com.termux/files/usr/bin/sh
while :; do
  llama-server -m $HOME/models/gemma-4-E2B-it-Q4_0.gguf --host 127.0.0.1 --port 8087 \
    -t 2 -c 4096 -np 1 --metrics --cache-ram 0 --reasoning off --reasoning-budget 0
  sleep 15
done
```

Make it executable with `chmod +x ~/models/run.sh`. On a phone:

- `--cache-ram 0` matters, because the default prompt cache pushes everything into swap.
- `-t 2` leaves the other cores free for the dashboard.
- Gemma 4 E2B reads prompts about 9× faster than a 4B model on a phone CPU.

### B4. Start at boot

Create `~/.termux/boot/start.sh` and make it executable:

```sh
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
sshd
crond
cd ~/station && nohup python -W ignore station.py serve >> log.txt 2>&1 &
nohup ~/models/run.sh >> ~/models/log.txt 2>&1 &
```

Then add two scheduled jobs with `crontab -e`:

```
0 8 * * *   cd $HOME/station && python station.py digest   >> log.txt 2>&1
*/5 * * * * cd $HOME/station && python station.py watchdog >> log.txt 2>&1
```

The first sends the morning brief at 08:00. The second restarts Station within five minutes if it ever stops.

✅ **Check:** run `python test_station.py`, which should end with `all checks passed`. Then reboot the phone.
`http://PHONE_IP:8085` should open from the PC.

> **Tip:** `ssh -p 8022 <user>@PHONE_IP` manages the phone from your PC. Run `whoami` in Termux for the user
> name, and `passwd` to set a password.

---

## Connect career-ops (CV writing)

[career-ops](https://github.com/career-ops-hq/career-ops) does the deep evaluation and writes the CV and cover
letter. It runs on your PC through Claude Code.

1. Install [Node.js LTS](https://nodejs.org), then Claude Code with `npm install -g @anthropic-ai/claude-code`.
   Run `claude` once and sign in.
2. Clone career-ops **next to** the `station` folder, or point `CAREEROPS` in `.env` at it:
   ```
   git clone https://github.com/career-ops-hq/career-ops.git
   cd career-ops && npm install
   ```
3. Follow career-ops' README to add your CV and profile. Two of its files matter to Station:
   - `modes/_brief.md` (from `_brief.template.md`): the screening rules career-ops scores with. Station's own
     quick score doesn't read it: it uses a scoring profile (see [Make the scoring yours](#make-the-scoring-yours)),
     so keep the two in step by hand.
   - `modes/_custom.md` (from `_custom.template.md`): your standing answers. CV runs are unattended, so
     career-ops reads these instead of asking you questions.
4. On the PC, `.env` needs `STATION_URL` (the address of Station) and the same `WORKER_TOKEN` as the server.
5. Run the worker every 15 minutes. Each run keeps checking for work every minute, and CV requests go first.
   - Windows, in cmd:
     ```
     schtasks /create /tn "Station worker" /sc minute /mo 15 /tr "\"C:\Path\To\pythonw.exe\" \"C:\Path\To\station\worker.py\" --log"
     ```
     `where pythonw` prints the path to use.
   - macOS or Linux: add `*/15 * * * * cd /path/to/station && python3 worker.py --log` with `crontab -e`.

✅ **Check:** in the career-ops folder, `claude -p "reply with ok"` prints `ok`. Do this first: it creates the
transcript folder Station counts spending from, and Station makes no Claude calls until it can see that. Then
`python worker.py` runs without errors.

**Spending limits.** Before each Claude call, the worker adds up what has been used so far, at API prices:

- `CV_LIMIT` (default $2.50): one CV and cover letter run. At the limit, the cover letter isn't started.
- `SCORE_LIMIT` (default $0.20): job scoring in any 5 hours. At the limit, jobs wait.
- `CLAUDE_OFF=1` stops every Claude call.

A call that has started is never cut off, so a run can end slightly over its limit.

---

## Gmail without an app password

Station can read Gmail through the Gmail API with a read-only sign-in instead of an app password. It can then
only read mail: it can't send, delete, label or mark anything as read, and you can revoke it at any time from
[your Google account](https://myaccount.google.com/permissions). App passwords keep working, and stay the default.

**Set up the Google side once, in your browser:**

1. At https://console.cloud.google.com, create a project, for example `station-mail`.
2. *APIs & Services → Library → Gmail API → Enable.*
3. *Google Auth Platform:* fill in *Branding* (app name and support email). Under *Audience*, choose **External**
   and add your Gmail address as a **test user**. Under *Data access*, add the `gmail.readonly` scope.
4. *Clients → Create client → Desktop app*, then download the JSON and save it as `google_client.json` next to
   `station.py` (or set `GOOGLE_CLIENT_FILE` to where you saved it).

**Then sign in once per Gmail address:**

1. In `.env`, set `GMAIL_AUTH=oauth`.
2. Run `python station.py gmail-login`. Your browser opens Google's consent screen; when you allow it, the
   terminal prints `signed in as you@gmail.com`. If no browser opens, open the printed link yourself.
3. The sign-in is saved in `gmail_tokens/<address>.json`. Each saved address is read; delete its file to stop.

**On the phone:** run `python station.py gmail-login` in Termux and tap the printed link. The phone's browser
and Termux share `127.0.0.1`, so the sign-in comes back to Station. You can also sign in on the PC and copy the
`gmail_tokens/` folder and `google_client.json` to the phone.

Google expires sign-ins after 7 days while the app is in Testing mode. Publishing it for personal use
(unverified, clicking through Google's warning once) should avoid that, but check. Either way, when the
sign-in lapses Station says "sign in again: python station.py gmail-login".

`google_client.json` and `gmail_tokens/` are gitignored. Token files are readable only by you on Linux, macOS
and Termux; on Windows the file is only marked read-only, so keep the folder in your own user profile.

---

## Optional extras

<details>
<summary><b>Push notifications (ntfy)</b></summary>

Install the [ntfy app](https://ntfy.sh) on your phone and pick a hard-to-guess topic name. Set
`NTFY_URL=https://ntfy.sh/<your-topic>` in `.env`. The morning brief and fresh job finds then arrive as pushes.

To keep notifications private, self-host ntfy. On a Termux phone:

1. Download the `linux_arm64` build from [ntfy's releases](https://github.com/binwiederhier/ntfy/releases) into
   `~/ntfy/`, and run `pkg install proot`. Android blocks the plain binary, and `proot` gets around that.
2. Create `~/ntfy/server.yml` with `base-url: "http://PHONE_IP:8086"` and `listen-http: "PHONE_IP:8086"`.
3. Add `while :; do proot $HOME/ntfy/ntfy serve -c $HOME/ntfy/server.yml; sleep 15; done` as `~/ntfy/run.sh`
   to the boot script.
4. Set `NTFY_URL=http://PHONE_IP:8086/station`.

</details>

<details>
<summary><b>Salary market data (Adzuna)</b></summary>

Register at [developer.adzuna.com](https://developer.adzuna.com) and set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`.
Station stays under 150 calls a day and 2,000 a month, and caches results. If Adzuna refuses the phone's address,
put the keys on the PC too and set `ADZUNA_VIA=pc` on the server. Without Adzuna, salaries come from the ad's own
pay and the employer's other ads.

</details>

<details>
<summary><b>Application replies that arrive as phone notifications</b></summary>

Some employers reply through apps rather than email. To count those too, install a notification forwarder such
as [SmsForwarder](https://github.com/pppscn/SmsForwarder) on your everyday phone. Point it at
`http://<station>:8085/notify` as a POST webhook with fields `app`, `title` and `text`. Login codes and
one-time passwords are dropped before anything is stored.

</details>

<details>
<summary><b>Open Station from anywhere (Cloudflare Tunnel)</b></summary>

Station can answer on a public address behind a [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/)
login. It uses a separate port that checks Cloudflare's signed login on every request and allows one email address.

1. Create a tunnel and an Access application for your hostname, with a policy that allows only your email.
2. In `.env`, set `PUBLIC_PORT` (e.g. `8090`), `ACCESS_TEAM`, `ACCESS_AUD` and `ACCESS_EMAIL`. The port stays shut
   until all four are set.
3. Point the tunnel at `http://127.0.0.1:<PUBLIC_PORT>`. **Never point it at 8085, which has no login.**

The worker and notification routes aren't available there. List any extra pages that must stay private in
`PRIVATE_EXTRAS`.

</details>

---

## Check that it all works

- [ ] The dashboard opens, and the Server page shows the model as running
- [ ] Jobs appear and get a *Pre* score within a few minutes
- [ ] Passing jobs get a *career-ops* score within about 15 minutes while the PC is on
- [ ] *Create CV + cover letter* on a strong job produces two PDFs and a zip download
- [ ] (with ntfy) a push arrives for a fresh job, and for the 08:00 brief

---

## Making it yours

| To change | Where |
|---|---|
| Who jobs are judged for | `CANDIDATE`, `CANDIDATE_LEVEL` and `HOME_CITIES` in `.env`; the quick score's rules in a scoring profile (`PROFILE`, below); career-ops' deep score in its `modes/_brief.md` |
| Companies and searches watched | The *Job sources* card on the Jobs page. Paste a careers link from Greenhouse, Lever, Ashby, SmartRecruiters or Workday. The built-in examples are only a starting point. |
| Countries and currencies | `COUNTRIES`, `CITY_COUNTRY` and `ADZUNA_CC` in `station.py` |
| Skills shown as "on your CV" | `CV_SKILLS` |

### Make the scoring yours

The quick score follows a **scoring profile**, a JSON file of rules. With `PROFILE` empty, Station uses
`profiles/uk-data-analyst.json`: the rules it ships with, for junior data roles in the UK, Ireland, the Netherlands
and Germany. To judge jobs for someone else:

1. Write the keys you want to change to `profiles/<name>.local.json`. Git ignores that name, and `profile.json`.
   Each key you set replaces the default's value as a whole, so a profile that sets `flags` lists every flag it
   wants. A key set to `null` or `[]` turns that rule off, except `archetypes` and `weights`, which can't be
   empty.
2. Set `PROFILE=profiles/<name>.local.json` in `.env`. The path is absolute, or relative to the station folder.
3. Restart `serve`. A missing file, an unknown key or a wrongly typed key stops it at startup with the key and the
   fix. Edits to the file itself are picked up on the next job.
4. Back up `station.db`, then run `python station.py rescore`. It clears the quick scores of jobs you haven't applied
   to, started a CV for or closed, and the model judges them again as it gets to them (about a minute each on a
   phone). career-ops' scores are kept.

A profile for other roles should also change its job sources' search queries, on the *Job sources* card. The
profile decides which titles are kept, not what is searched for, and the built-in sources search for data roles.

| Key | What it does |
|---|---|
| `wanted_titles` | Regular expressions, joined with `\|` and case-insensitive. Company boards and LinkedIn searches keep only matching titles. |
| `archetypes` | The role types the model picks from: `id`, `label`, `score` (role fit, 1–5), and optionally `hint` (prompt text) and `disqualify` (the reason a job of that type fails). |
| `title_disqualifiers` | `patterns` and a `reason`. A matching title fails at once, without the model. |
| `max_years` | The most years an ad may ask for. More fails, as "asks N+ years". |
| `locations` | Rules checked in order; the first whose conditions all hold gives the location score. Conditions: `country`, `cities` (one appears in the location), `near_home` (one of `HOME_CITIES`), `mode` (`remote`, `hybrid`, `onsite` or `not stated`) and `sponsored` (the ad offers visa sponsorship). A rule with no conditions matches everything. `says` is the explanation, with `{country}` filled in; `flag` adds a flag. |
| `pay` | `neutral` (default 3.5), used when the ad states no pay or no rule covers it, and `rules`. The first rule for the ad's `currency` applies; with `floor_by_country`, only in those countries. `floor` fails the job with `floor_reason` when the bottom of the range (`floor_on: "lowest"`, the default) or its top (`"highest"`) is under it. The band with the highest `from` at or under the bottom of the range gives the score; a band's `note` costs half a point. Reasons and notes can use `{salary}`, `{salary_max}`, `{floor}` and `{country}`. |
| `stacks` | `names`, and `disqualify` or `flag`. Matches when the model reads one of the names as the ad's primary stack. |
| `flags` | Yes/no questions for the model: `field`, `ask` (its line in the prompt), and `disqualify` or `flag`. A flag is shown on the job and never changes the score. |
| `ad_language` | `words` and a `reason`. An ad of over 80 words, more than 4% of them from the list, fails. |
| `always_pass` | Companies, for example where you have a referral. Years and the pay floor don't fail them, and the score is at least 3.5. Title rules, stacks and every other disqualifier still apply. |
| `weights` | `role`, `pay`, `location` and `cv`: how much each part counts. |
| `about` | Free text. |

Pay is read by code, not the model. As well as £, € and $ figures, that covers Indian pay in lakhs (`25-40 Lacs PA`,
`₹ 30–45 LPA`, and `40L-60L` for a job in India) and in rupees (`CTC: INR 40,00,000`), so an INR rule works like
any other. A single figure counts only with a pay word in the same clause (LPA, per annum, per year, CTC, salary,
package, compensation, pay), and never when it counts users or merchants or is an insurance cover. So "CTC: 45
lakh" is pay, but "competitive salary, health insurance cover of 5 lakhs" and "50 lakh users" are not. An example for senior backend roles:

```json
{
  "about": "Senior backend roles: hybrid in two cities, or Germany with sponsorship",
  "wanted_titles": ["\\b(backend|platform|software) (engineer|developer)"],
  "archetypes": [
    {"id": "backend", "label": "backend engineer", "score": 4.5},
    {"id": "other_software", "label": "software engineer", "hint": "other software engineering", "score": 3.0},
    {"id": "not_engineering", "label": "non-engineering", "score": 1.0, "disqualify": "not an engineering role"}],
  "title_disqualifiers": {"patterns": ["\\b(engineering manager|director|head of|vp)\\b"], "reason": "manager title"},
  "max_years": 12,
  "locations": [
    {"cities": ["Manchester", "Edinburgh"], "mode": "hybrid", "score": 5.0, "says": "hybrid in a target city"},
    {"cities": ["Manchester", "Edinburgh"], "mode": "not stated", "score": 4.0, "says": "in a target city",
     "flag": "work mode not stated"},
    {"country": "Germany", "sponsored": true, "score": 4.0, "says": "in Germany, with visa sponsorship"},
    {"score": 1.0, "says": "in {country}, outside your targets"}],
  "pay": {"rules": [{"currency": "GBP", "floor": 60000, "floor_on": "highest", "floor_reason": "pay tops out under £{floor:,}",
                     "bands": [{"from": 0, "score": 3.5}, {"from": 60000, "score": 4.5}]}]},
  "stacks": [{"names": ["Java", "Spring Boot"], "disqualify": "Java stack"}],
  "flags": [{"field": "manages_people", "ask": "true if the role manages a team", "flag": "manages people"}],
  "ad_language": null,
  "always_pass": ["Northwind Traders"]
}
```

Private extra pages that imported the old constants need their replacements: `wanted_title(title)` for
`ROLE_TITLE`, `scoring_profile.active()["archetypes"]` for `ARCHETYPES`, `scoring_profile.facts_schema(...)` for
`FACTS_SCHEMA`, `role_label(id)` for `ROLE`, and `location_rule(job, facts)` for `location_score`.

### Adding your own page

Station can load extra pages without changes to `station.py`. Put a module next to it, say `notes.py`, and list
it in `.env` as `EXTRAS=notes` (several: comma-separated). Every attribute is optional:

| Attribute | Purpose |
|---|---|
| `TAB = (position, "/notes", "Notes")` | Adds a tab at that position in the navigation |
| `render(c, q)` | Returns `(title, chips_html, body_html)`; `c` is the SQLite connection, `q` the query string |
| `SCHEMA` | SQL run at start-up for the module's own tables |
| `start()` | Starts background threads with the server |
| `NET = (("name", seconds, step),)` | Network jobs run on a timer; `step(c)` returns a status line |
| `daily(c)` | Once-a-day work for the local model |
| `get(handler, u)`, `post(handler, u, size)`, `form(handler, c, u, data)` | Extra HTTP routes; return `True` when handled |
| `on_notification(c, app, title, text, at)` | Sees each forwarded phone notification |
| `problems(c, since)`, `owns(problem)`, `quiet(problems)` | Lines for the morning brief |
| `status(health)` | `(href, text, css_class)` for the bottom status bar |
| `digest(c, since)`, `cli(cmd, c)` | Extra digest lines; a `python station.py <cmd>` command |

Modules can `import station` to reuse its helpers, such as `station.chip`, `station.bars` and `station.env`. The
test suite has a minimal example.

---

## Security and privacy

- **The main port has no login.** Anyone who can reach port 8085 can see everything. Keep `STATION_HOST` at `127.0.0.1`
  or your Tailscale address, and never forward the port on your router.
- **PC endpoints** (`/api/work`, `/api/score`, `/api/go`, `/api/file`, ...) require `WORKER_TOKEN`. `/notify`
  doesn't, so it relies on the network being private.
- **Your data stays local.** The database, logs, CVs and `.env` are gitignored. Never commit `.env`.
- **The worker gives Claude Code full permissions inside the career-ops folder**, as career-ops' own batch runner
  does, because nobody is there to approve prompts. Keep that folder free of anything you wouldn't want edited.
- **Application tracking reads your mail.** It looks only at messages that mention a company you've marked as
  applied, and skips job alerts and "jobs you might like" mail. It does read the message bodies.
- **LinkedIn.** Station reads LinkedIn's public job pages one request every 20 s and backs off for up to an hour
  when refused. Automated access may still break LinkedIn's terms, so use it at your own discretion.

---

## Troubleshooting

| Symptom | Try |
|---|---|
| Dashboard won't open | Is `serve` running? Does `STATION_HOST` match the address you're opening? With Tailscale, is it connected on both devices? Check `log.txt`. |
| No jobs appear | Check `GMAIL_ACCOUNTS` (or, with `GMAIL_AUTH=oauth`, that `gmail_tokens/` has your address) and that you get LinkedIn job alerts. The Server page's *Job sources* card shows each source's and each mailbox's last error. |
| Scores never arrive | Is `llama-server` running? `curl 127.0.0.1:8087/health` should answer. On a phone, the model pauses below 20% battery when unplugged, or above 42 °C. |
| No career-ops scores | The PC must be on and logged in. Run `python worker.py` by hand to see the error, and check `worker.log`. |
| "sign in again: python station.py gmail-login" | The read-only Gmail sign-in lapsed or was revoked. Run `python station.py gmail-login` again. Until then that address isn't read. |
| "LinkedIn paused" | LinkedIn refused a request. Station waits, and the PC worker relays requests meanwhile. Nothing to do. |
| Phone gets slow | Lower `-c` or `-t` in `run.sh`, and keep `--cache-ram 0`. |

---

## Reference

| Command | What it does |
|---|---|
| `python station.py serve` | Runs the dashboard and all background work |
| `python station.py digest` | Writes today's brief if needed and pushes it |
| `python station.py watchdog` | Starts `serve` if it isn't running (Linux and Termux) |
| `python station.py collect` | One manual pass of the collectors |
| `python station.py gmail-login` | One-time read-only Gmail sign-in in the browser, for `GMAIL_AUTH=oauth` |
| `python station.py rescore` | After a scoring profile change: clears the quick scores of jobs you haven't acted on, so they're judged again |
| `python worker.py` | One PC worker run (career-ops scoring and CVs) |
| `python test_station.py` | The test suite: temporary databases and fake servers, no network or model needed |

| File | Role |
|---|---|
| `station.py` | The server: collectors, scoring, salary engine, pages and API |
| `scoring_profile.py` | Loads and checks the scoring profile; builds the model's facts prompt from it |
| `profiles/uk-data-analyst.json` | The default scoring profile: the rules Station shipped with |
| `access.py` | Checks the Cloudflare login for an optional public address |
| `mail_source.py` | Reads Gmail for job alerts and replies, over IMAP or the Gmail API |
| `monitor.py` | Device and model stats for the Server page |
| `worker.py` | The PC side: career-ops runs, LinkedIn and Adzuna relay |
| `usage.py` | Counts Claude tokens on the PC for the Server page |
| `docs/` | The website |

Ports: 8085 dashboard, 8087 model (local only), 8086 self-hosted ntfy. Runtime files (all gitignored):
`station.db`, `log.txt`, `logos/`, `files/`, `li_gate.json`, `serve.pid`, `gmail_tokens/`.

---

## Credits and sources

- [career-ops](https://github.com/career-ops-hq/career-ops) (MIT): job evaluation, the CV and cover letter
  pipeline, and the screening rules Station mirrors
- [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT): `llama-server`, which runs the local model
- [Gemma 4 E2B](https://huggingface.co/google/gemma-4-E2B-it) by Google, GGUF build by
  [ggml-org](https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF), under the
  [Gemma terms of use](https://ai.google.dev/gemma/terms)
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code) by Anthropic, which drives career-ops
- [Termux](https://termux.dev), [Tailscale](https://tailscale.com) and [ntfy](https://ntfy.sh)
- Data:
  - [Adzuna API](https://developer.adzuna.com)
  - public job board APIs from [Greenhouse](https://developers.greenhouse.io/job-board.html),
    [Lever](https://github.com/lever/postings-api),
    [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api),
    [SmartRecruiters](https://developers.smartrecruiters.com/docs/posting-api) and Workday
  - Google Careers and LinkedIn's public job pages

## Licence

[MIT](LICENSE). The models, data sources and services above keep their own licences and terms.
