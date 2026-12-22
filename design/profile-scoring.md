# Scoring rules from a profile file

## Goal

The quick score (Gemma's facts plus `score_parts`), the facts prompt and the title filter for company boards and
LinkedIn search are all driven by a JSON profile instead of rules written into `station.py`. Today's rules become
the committed default profile, so a fresh install collects and scores exactly as it does now.

## Out of scope

- The search queries of job sources (`DEFAULT_SOURCES`, sources saved in `meta`, and Workday's fallback queries).
  They stay source settings. The profile decides which titles are kept, not what is searched for.
- `level()` and its `SENIOR` pattern. They set the pay level for salary estimates, not the quick score, and they
  stay as they are.
- career-ops' deep score and `worker.py`, which still sends career-ops its own `_brief.md`.
- Company-type preference (MNC or startup), Naukri and Instahyre parsers, the `daily` command, and LinkedIn fetching.
- Crore amounts and monthly salaries in the INR parser. Only the yearly lakh and rupee forms below are handled.
- Reloading the profile while `serve` runs. A changed `PROFILE` takes effect when serve restarts.

## Acceptance criteria

All automated checks are in `python test_station.py`, which runs offline with a fake model server and temporary
folders. Section names refer to its `# ---` comments.

1. **Profile file.** With `PROFILE` unset, `scoring_profile.active()` loads `profiles/uk-data-analyst.json`. With
   `PROFILE=<path>` (absolute, or relative to the repo folder) it loads that file over the default, key by key.
   Every existing assert in `test_station.py` passes without being edited, including the job-source tests. *Test:*
   the unchanged file, plus `# --- scoring profiles: loading`. That section checks that a missing file, an unknown
   key and a wrongly typed key each raise `ValueError`, and that the message names the file and the key and says to
   fix it or leave `PROFILE` empty.
2. **Committed default, ignored personal files.** `profiles/uk-data-analyst.json` is tracked. `.gitignore` has
   `profile.json` and `profiles/*.local.json`. *Command:* `git check-ignore profiles/x.local.json profile.json`
   prints both paths, and `git ls-files profiles` prints only `profiles/uk-data-analyst.json`.
3. **What the profile controls.** These keys are all optional:
   - wanted titles;
   - archetypes;
   - title disqualifiers;
   - the most years an ad may ask for;
   - ordered location rules (country, cities, near home, work mode, sponsorship);
   - pay rules (currency, floor, which end of the range the floor applies to, bands);
   - stacks;
   - flags;
   - ad language;
   - always-pass companies;
   - weights.

   *Test:* `# --- scoring profiles: example backend profile` uses a fixture profile written to the temp folder and
   checks one case for each key. A missing key falls back to the default profile's value. A key set to `[]` or
   `null` turns that rule off, except `archetypes` and `weights`, which can't be empty.
4. **Facts follow the profile.** `facts_schema(prof)` and `facts_prompt(prof)` are built from the profile. They
   always ask for archetype, years, work mode, travel, pay text, CV match and missing tools. They ask for a flag's
   field only if the profile has that flag, for `primary_stack` only if it has stacks, and for `sponsors_visa`
   only if a location rule needs sponsorship. *Test:* `# --- scoring profiles: facts` checks the schema's field set
   for both profiles, that archetype ids appear in the enum and the prompt, that the default prompt asks nothing
   about stacks or sponsorship offers, that the example prompt doesn't mention Dutch or German, and that each
   prompt is at most 2,400 characters before the candidate text.
5. **Indian pay read by code.** `inr_pay` turns "25-40 Lacs PA", "₹ 30–45 LPA", "Salary: INR 40,00,000", "40L-60L" and
   "up to 45 LPA" into yearly INR `{lo, hi}`. `stated_pay` calls it, so `job_pay`, the salary step and the quick
   score all see the result. The model's `pay_text` is used only if its numbers appear in the ad. *Test:*
   `# --- Indian pay` has a table of those strings, expected values and negatives ("40 L of water" in a UK job,
   "bonus of 5 lakh", and lone figures with no pay word in their clause, or with a count or cover by them: "We serve
   50 lakh merchants", "Insurance cover of 5 lakhs", "We processed INR 50,00,000 in transactions", a bare
   "INR 40,00,000", "Salary is competitive and we serve 50 lakh merchants", "Salary best in industry, we serve 50
   lakh merchants", "Package includes health cover of 5 lakhs", "We built Google Pay features used by 50 lakh
   merchants", "Our pay platform serves 10 lakh users", "Benefits: competitive salary, ESOPs, health insurance
   cover of 5 lakhs"). The existing `stated_pay` asserts stay green.
6. **Pay rules apply to any currency.** A rule with `floor_on: "highest"` scores as follows:
   - the top of the stated range is below the floor: disqualifies;
   - the range crosses the floor: 3.5;
   - the range starts at or above the floor: 4.5;
   - no stated pay: neutral 3.5.

   The default's GBP and EUR rules score exactly as today. *Test:* `# --- scoring profiles: example backend
   profile` covers the four pay cases, including a single figure and "up to" with no lower end. The existing EUR
   permit and GBP asserts cover the default.
7. **Everything that reads the facts follows the profile.** The reasons, `pre_explain`, the parts bars in
   `job_detail`, `cal_levels`, the role chart and fail-reason chart in `trends_section`, `company_pay`, `level_what`
   and the salary-trend fallback all take labels and rules from the profile. The morning brief reads only
   career-ops' reasons, so it needs no change. *Test:* `# --- scoring profiles: example backend profile` renders
   `job_detail` and `trends_section` for example-profile jobs and asserts that "data/ML" and "Dutch" don't appear.
   *Command:* `rg -n "not_data|Dutch|data/ML|data_analyst|PERMIT_EUR|ROLE_TITLE" station.py` prints nothing.
8. **Wanted titles.** The SmartRecruiters, Google and Workday collectors and `store_found` keep a job only if
   `wanted_title(title)` matches. The default reproduces today's `ROLE_TITLE` exactly. *Test:* `# --- scoring
   profiles: wanted titles`. With the example profile, `store_found` stores a backend title and skips "Data
   Analyst". Under the default, the existing source tests (test_station.py:899-1016) pass unchanged.
9. **`python station.py rescore`** clears `pre_score`, `pre_verdict`, `pre_reasons` and `pre_facts` on jobs with
   no `applied_at`, no `go_status` and no `closed_at`. It sets `co_status` from `queued` back to null on those jobs,
   clears cached `pay='{}'` misses so the new parser reads them again, drops the live calibration table, and prints
   `reset N jobs`. *Test:* `# --- rescore` covers an applied job, a CV-ready job, a closed job, a queued job and a
   career-ops-scored job, checking the count and which columns changed.
10. **Local profile, built during the build.** The developer creates `profiles/<name>.local.json` from the owner's
    requirements and from `../career-ops/modes/_brief.md` and `../career-ops/modes/_profile.md`. Those two files are the only
    ones outside the repo that the owner allowed the developer to read. The values are copied by hand and the files
    are not parsed at runtime. The local profile is git-ignored and never committed. *Check:* `git status --short`
    doesn't list it, and `PROFILE=profiles/<name>.local.json python -c "import station, scoring_profile;
    station.load_env(); scoring_profile.active()"` loads it without an error.
11. **Tests for the example profile** (fictional company names only). Each case below checks the verdict, the
    score and the reasons:
    - a Senior backend hybrid role in a target city passes;
    - an on-site role in a target city is flagged;
    - a target-city role with no stated work mode scores location 4.0 and is flagged "work mode not stated";
    - an Engineering Manager role fails;
    - a role with Java or Spring as the primary stack fails;
    - a Berlin role that offers sponsorship scores location 4.0, and without sponsorship 1.0;
    - an always-pass company passes despite too many years, pay below the floor and a 1.0 location (score at least
      3.5), but still fails with a disqualifying title or stack.
12. **README.** A "Make the scoring yours" section explains the profile keys with a short example. The
    "Station's quick scores follow the same rules" claim and the `_brief.md` entry in the *Making it yours* table
    are replaced. The section says to change `PROFILE`, restart serve, then run `rescore`, and that a profile for
    other roles should also set its sources' search queries. `.env.example` gains `PROFILE=` with a one-line
    comment. *Command:* `rg -n "quick scores follow" README.md` prints nothing.

## Design

### Modules touched

| File | Change |
|---|---|
| `scoring_profile.py` (new) | Loads, checks and caches the profile. Builds the facts schema and prompt from it. |
| `profiles/uk-data-analyst.json` (new, committed) | Today's rules as data. |
| `station.py` | The scoring section and the title filter read the profile. Adds the INR parser and the `rescore` command. Updates the readers of facts. |
| `test_station.py` | New sections listed in the Test plan. Existing asserts are not edited. |
| `.gitignore`, `.env.example`, `README.md` | Ignore entries, `PROFILE=`, and the "Make the scoring yours" section. |
| `profiles/<name>.local.json` (git-ignored) | The owner's profile, created during the build (criterion 10). |

`scoring_profile.py` doesn't import `station`, which avoids a cycle. It reads `PROFILE` from `os.environ`, which
`station.load_env` has already filled. Don't name the module `profile.py`, because that shadows the standard
library's `profile` module.

### Profile format

The values below are the committed default, and they reproduce today's code exactly. Every top-level key is
optional in a user profile. A key that is present replaces the default's value as a whole. There is no deep merge,
so a profile that sets `flags` must list every flag it wants. Any other top-level key is an error, except `about`,
a free-text description.

```json
{
  "about": "Junior UK/EU data roles: the rules Station shipped with.",
  "wanted_titles": ["\\bdata (scien|analy|engineer)|analytics|machine learning|\\bml\\b|\\bai (engineer|scientist)|applied scientist|research scientist|business intelligence|\\bbi (developer|analyst|engineer)|insights? analyst|quantitative (analyst|research)|decision scien"],
  "archetypes": [
    {"id": "data_analyst", "label": "data analyst", "hint": "incl. BI analyst", "score": 4.5},
    {"id": "data_scientist", "label": "data scientist", "hint": "incl. applied scientist", "score": 4.5},
    {"id": "ml_engineer", "label": "machine learning engineer", "hint": "incl. AI engineer", "score": 4.5},
    {"id": "analytics_engineer", "label": "analytics engineer", "score": 4.5},
    {"id": "other_data_or_ai", "label": "data or AI", "hint": "another data/AI role", "score": 3.0},
    {"id": "not_data", "label": "non-data", "hint": "main skill outside data/ML, e.g. sales, pure front-end, hardware",
     "score": 1.0, "disqualify": "not a data/ML role"}],
  "title_disqualifiers": {"patterns": ["\\b(senior|sr\\.?|snr\\.?|lead|principal|staff|head|manager|director|vp)\\b"],
                          "reason": "senior title"},
  "max_years": 4,
  "locations": [
    {"country": "United Kingdom", "mode": "remote", "score": 5.0, "says": "fully remote in the UK"},
    {"country": "United Kingdom", "near_home": true, "score": 4.75, "says": "near home"},
    {"country": "United Kingdom", "score": 3.25, "says": "elsewhere in the UK, so a move or commute"},
    {"country": "Netherlands", "score": 3.75, "says": "in {country}, an English-speaking relocation option"},
    {"country": "Ireland", "score": 3.75, "says": "in {country}, an English-speaking relocation option"},
    {"country": "Germany", "score": 3.25, "says": "in Germany, a relocation option"},
    {"score": 1.0, "says": "in {country}, outside your target countries"}],
  "pay": {"neutral": 3.5, "rules": [
    {"currency": "GBP", "bands": [{"from": 0, "score": 2.0, "note": "salary £{salary:,} under £30k"},
                                  {"from": 30000, "score": 4.5}]},
    {"currency": "EUR", "floor_by_country": {"Netherlands": 52284, "Ireland": 40904, "Germany": 45934},
     "floor_reason": "€{salary:,} below {country} permit minimum", "bands": [{"from": 0, "score": 4.5}]}]},
  "stacks": [],
  "flags": [
    {"field": "no_sponsorship", "ask": "true only if the ad says it cannot sponsor visas or applicants must already have the right to work", "disqualify": "no sponsorship"},
    {"field": "needs_dutch_or_german", "ask": "true if Dutch or German is required (fluent, C1, native)", "disqualify": "needs Dutch/German"},
    {"field": "security_clearance", "ask": "true if an active clearance (SC, DV, etc.) is required", "disqualify": "security clearance"}],
  "ad_language": {"words": ["und", "der", "die", "wir", "mit", "für", "het", "een", "voor", "wij", "zijn", "jij"],
                  "reason": "needs Dutch/German"},
  "always_pass": [],
  "weights": {"role": 0.35, "pay": 0.25, "location": 0.25, "cv": 0.15}
}
```

How each key is read:

- **Patterns** (`wanted_titles`, `title_disqualifiers.patterns`). These are regular expressions joined with `|` and
  compiled case-insensitively, with nothing added around them. The default strings are copied from today's
  `ROLE_TITLE` and `SENIOR`, so the matches are identical.
- **Archetypes.** An archetype with `disqualify` fails the job with that text as the reason. `label` is the
  human-readable name and replaces `ROLE`. `hint` is optional prompt text.
- **Years.** `max_years` is the most years an ad may ask for. More than that disqualifies, with the reason
  "asks N+ years".
- **Locations.** The first rule whose conditions all match gives the location score. The conditions are:
  - `country` equals `country(location)`;
  - one of `cities` appears in the lower-cased location;
  - `near_home` matches `HOME_CITIES`, using the same test as today;
  - `mode` equals `work_mode(f)`, which can be `"not stated"`;
  - `sponsored: true` needs `f["sponsors_visa"]` to be true.

  A rule with no conditions catches everything. An optional `flag` adds a flag. `says` is the explanation text,
  and `{country}` in it is filled in.
- **Pay.** The first rule whose `currency` matches `f["currency"]` applies. If the rule has `floor_by_country`,
  it applies only when the job's country is in that map. If no rule applies, or the ad states no pay, the score is
  `neutral`.
  - `floor` (or the country's floor in `floor_by_country`) disqualifies, with `floor_reason`, when the figure named
    by `floor_on` is below it.
  - `floor_on` is `"lowest"`, meaning the bottom of the stated range (the default, as today's EUR permit check), or
    `"highest"`, meaning the top of the range.
  - The band with the highest `from` at or not above the bottom of the stated range gives the pay score. A band's
    `note` is a penalty note worth 0.5, as today.
  - For a single figure, the bottom and the top are the same number. For "up to X", both are X.
- **Stacks.** Each entry is `{"names": [...], "disqualify": "..."}` or `{"names": [...], "flag": "..."}`. It
  matches when a name equals an item in `f["primary_stack"]`, case-insensitively.
- **Flags.** Each entry has a `field` (a boolean the model fills in), `ask` (the prompt line), and exactly one of
  `disqualify` or `flag`. A flag is a reason shown on the job and in the explanation. It never changes the score.
- **Ad language.** If set, an ad of more than 80 words where more than 4% of the words are in `words` disqualifies
  with `reason`. Those thresholds stay in the code. Reasons are deduplicated, so the matching flag and the ad check
  give one "needs Dutch/German", as today.
- **Always pass.** A name matches when `mentions(core_name(name), core_name(company))` is true. For a matching
  company:
  - the years check and the pay floor raise no disqualifier;
  - location and pay are still computed and shown, but the score is raised to at least 3.5;
  - disqualifying titles and stacks still apply, and so do every other disqualifier the owner didn't name: archetype
    `disqualify`, flags with `disqualify`, and ad language.
  - When a disqualifier remains, the usual 2.5 cap and FAIL apply, and the 3.5 minimum doesn't.
- **Weights** multiply the role, pay, location and CV-match parts.
- **Keys that can't be off.** `archetypes` and `weights` set to `null` or `[]` are errors, because the model needs
  role types to choose from and the score needs its weights.
- **Defaults inside keys.** `pay.neutral` left out, `null` or `0` means 3.5. A profile with no location rules, or
  none that fits a job, scores the location a neutral 3.5 with the text "in {country}".
- **Reason text.** `floor_reason` and a band's `note` are format strings with `{salary}` (bottom of the range),
  `{salary_max}` (top), `{floor}` and `{country}`. A missing `floor_reason` reads "pay below the floor of N".
- **Reason order.** Title, years, archetype, flags in profile order, ad language, stacks, then the pay floor. Today
  the ad-language check shared a slot with the Dutch/German flag, so in the one case where the ad check fires, the
  flag is false and the clearance flag is true, "needs Dutch/German" now comes after "security clearance". Scores
  and verdicts don't change.

The INR pay rule the owner asked for is written like this, using the general fields:

```json
{"currency": "INR", "floor": F, "floor_on": "highest", "floor_reason": "...",
 "bands": [{"from": 0, "score": 3.5}, {"from": F, "score": 4.5}]}
```

Here `F` is the floor in rupees. Below the floor at the top of the range disqualifies. A range that crosses the
floor scores 3.5. A range starting at or above the floor scores 4.5. No stated pay is neutral, 3.5.

The travel penalty (0.75), the dq cap (2.5) and the verdict cut-offs (3.0 and 3.5) stay as code constants.

### New units

`scoring_profile.py`:

```python
DEFAULT_PATH: str                                   # <repo>/profiles/uk-data-analyst.json
def active() -> dict                                # PROFILE or the default; cached per (path, mtime)
def load(path: str) -> dict                         # read, check, lay over the default; ValueError says file, key, fix
def facts_schema(prof: dict) -> dict                # JSON schema for llm_json
def facts_prompt(prof: dict) -> str                 # system prompt, still with the "{candidate}" placeholder
def archetype(prof: dict, archetype_id: str) -> dict | None
```

`station.py`. Each function is under about 40 lines, and `score_parts` only composes the others:

```python
def wanted_title(title: str) -> bool                # replaces ROLE_TITLE.search at :434, :465, :565, :649
def work_mode(f: dict) -> str                       # f["work_mode"], or "remote"/"not stated" from older facts' fully_remote
def always_pass(job) -> bool                        # company on the profile's always_pass list
def title_disqualifier(job) -> str | None           # matched title text, or None (applies to always-pass companies too)
def location_rule(job, f: dict) -> dict             # first matching location rule
def pay_score(f: dict, country: str) -> tuple[float, list[str], list[str], str | None]  # comp, dq, notes, currency judged
def fact_checks(job, f: dict) -> tuple[list[str], list[str]]  # (dq, flags) from archetype, years, flags, stacks, ad language
def verdict_for(score: float, dq: list[str]) -> str # the one copy of FAIL/MARGINAL/PASS; replaces three inline copies
def score_parts(job, f: dict) -> dict               # same keys as today, plus "flags" and "pay_currency"
def role_label(archetype_id: str | None) -> str | None  # replaces ROLE[...]
def fail_reasons(row) -> list[str]                  # dq and notes of a FAIL row, re-derived under the current profile
def inr_pay(text: str, cur: str) -> dict | None     # {"lo", "hi", "cur": "INR", "per": "year", "text"}
def rescore(c) -> int                               # jobs reset
```

`fact_checks` and `pay_score` don't know about always-pass. `score_parts` asks `always_pass(job)` and leaves out
the years and pay-floor reasons it collected. This keeps the exception in one place.

Removed: `ROLE_TITLE`, `ARCHETYPES`, `FACTS_SCHEMA`, `PRE_PROMPT`, `PERMIT_EUR`, `ROLE` and `location_score`. The
`# The rules come from career-ops' modes/_brief.md` comment is replaced with one that points at the profile.
`foreign_language_ad(jd, words)` takes the words from the profile. `SENIOR` stays, but only `level()` uses it.

### Facts

The model always fills these fields:

| Field | Value |
|---|---|
| `archetype` | One of the profile's archetype ids. |
| `years_required` | Years the ad asks for. |
| `work_mode` | `remote`, `hybrid`, `onsite` or `not stated`. |
| `high_travel` | True if the role involves heavy travel. |
| `pay_text` | The pay exactly as written, up to 60 characters, or empty. |
| `cv_match` | How well the CV matches the ad. |
| `missing_tools` | Tools the ad asks for that the CV lacks. |

The profile adds a boolean for each flag's `field`, `primary_stack` (an array of at most 3 short strings) if the
profile has stacks, and `sponsors_visa` (a boolean) if a location rule has `sponsored`.

`salary_per_year` and `currency` leave the schema. Code fills them in. The prompt keeps today's header and its
`missing_tools` wording, so a reader can still compare it with the old prompt.

### Data flow

1. **Collecting.** The SmartRecruiters, Google and Workday collectors and `store_found` call `wanted_title`. The
   queries of each source are unchanged.
2. **The pre-screen.** `pre_evaluate` calls `title_disqualifier(job)`. If a pattern matches, the job fails without
   the model: score 2.0, and the profile's reason as `pre_reasons`. This also applies to always-pass companies.
3. **Reading the facts.** `llm_facts` calls `llm_json` with `facts_prompt(prof)` and `facts_schema(prof)`, and checks
   that the archetype is one of the profile's ids. Facts now run to about 15 fields, so `max_tokens` rises from 200
   to 300.
4. **Grounding.** `pre_evaluate` keeps `missing_tools` and `primary_stack` only when `in_text` finds them in the ad.
5. **Pay.** `pay = job_pay(c, job)`, or else `stated_pay(f["pay_text"], cur)` if `numbers_grounded(pay_text, jd)`.
   The result sets `salary_per_year` (lo, or hi if there is no lo), `salary_max` (hi, or lo if there is no hi) and
   `currency`. With no pay they are 0, 0 and `none`. `pay_score` reads `salary_max` with
   `f.get("salary_max") or f["salary_per_year"]`, so older facts still score.
6. **Scoring.** `calibrated` → `score_job` → `score_parts`, which calls `fact_checks`, `location_rule` and
   `pay_score`, applies the weights, then the always-pass rule, then `verdict_for`.
7. **Readers.**
   - `pre_explain`, `job_detail`, `cal_history`, `recalibrate_open` and `cal_agree` all go through `score_parts`
     and `verdict_for`.
   - `pre_explain` catches `KeyError` and `TypeError`, as `job_detail` already does. Then it returns: "These facts
     were read under another scoring profile. Run `python station.py rescore` to judge it again."
   - `trends_section` counts `role_label(...)` and `fail_reasons(row)`.
   - `company_pay` leaves out archetypes that disqualify.
   - `level_what` uses `role_label`. `estimate_salary`'s trend fallback uses the first archetype's label, which is
     "data analyst" by default, as today.
8. **`rescore`.** One `update` on the jobs it may reset (only those with a `pre_verdict`, so `N` counts jobs that
   had a quick score), one `update jobs set pay=null where pay='{}'`, and
   `meta(c, "calib", {**calib, "live": None})`. `main()` gets `elif cmd == "rescore"`, which prints
   `reset N jobs; they are judged again with <profile path> as the model gets to them`. The usage docstring lists
   `rescore`.
9. **Startup.** `main()` calls `scoring_profile.active()` once after `load_env()` for `serve`, `collect` and
   `rescore`, and stops with `sys.exit(str(e))` on `ValueError`. A bad profile then fails at startup with its fix,
   not in the middle of a run.

### INR parser

`inr_pay(text, cur)` handles:

- Lakh words before or after a figure or range: `lac`, `lacs`, `lakh`, `lakhs`, `LPA`, `L.P.A`, and "per annum".
  1 lakh is 100,000.
- `₹`, `INR` or `Rs.` with Indian digit grouping (`40,00,000`) or plain digits.
- A bare `L` suffix (`40L-60L`), but only when `cur == "INR"`, meaning the job is in India.
- "up to X" gives `lo: None`.

It rejects figures near `NOT_PAY` words, using the same sentence test as `stated_pay`, and figures that fail
`plausible(v, "INR")`. A lone figure (not a range) counts only with a pay word in its own clause: LPA, L.P.A,
per annum, p.a., per year, a year, annual(ly), yearly, /yr, CTC, salary, package, compensation or pay. A clause
ends at `;`, a line break, a full stop (not the dots inside "p.a." or "Rs."), ", " or "and". A lone figure is
also rejected when a count noun follows it (users, merchants, customers, downloads, installs, transactions) or
insurance, cover or medical comes up to two words before it. Without these rules, counts and benefits such as
"50 lakh merchants", "INR 50,00,000 in transactions" or "competitive salary, health insurance cover of 5 lakhs"
were read as pay, and could fail a good job on the pay floor. `stated_pay` ends with `return best[1] if best else inr_pay(text, cur) or labelled_pay(text, cur)`.

### Build steps

1. `scoring_profile.py` and `profiles/uk-data-analyst.json`. The scoring section and `wanted_title` read the
   profile. All existing tests are green.
2. The profile-driven facts schema and prompt, `inr_pay`, the pay rules, and every reader of facts
   (criterion 7).
3. `rescore`, the new test sections, the README and `.env.example`.
4. The local profile. Read `../career-ops/modes/_brief.md` and `../career-ops/modes/_profile.md`. They are the only
   files outside the repo the owner allowed, and only for this step. Combine them with the owner's requirements to write
   `profiles/<name>.local.json`, which holds wanted titles, archetypes, title rules, years, location rules
   (including a 4.0 "work mode not stated" rule for the target cities), the INR pay rule, stacks, flags and the
   always-pass list. Check that it is ignored (criterion 10). Don't commit it, and don't copy its values into
   tracked files.

## Reuse

- `country`, `city`, `home_cities` (location rules); `core_name`, `mentions` (always pass); `in_text` (grounding
  `primary_stack`); `numbers_grounded` (grounding `pay_text`); `plausible`, `PAY_RANGE["INR"]`, `NOT_PAY` (INR
  parser); `SYM` (currency symbols in explanations); `job_pay` (pay caching); `missing_tools` (unchanged);
  `llm_json` (unchanged); `meta` (calibration reset).
- Error style: the `gmail-login` branch of `main()`, which catches the error and calls `sys.exit(str(e))` with a
  message that says what to do.
- Tests: the `ThreadingHTTPServer` fake model at test_station.py:64, the `F`/`job` helpers at lines 52-55, and the
  source fixtures near line 899. New sections build facts as `{**F, ...}`.

## Decisions and risks

**Answers from the owner**

- **Reading career-ops.** The developer may read `../career-ops/modes/_brief.md` and `_profile.md`, those two files
  only, to build the git-ignored local profile in build step 4. Nothing reads them at runtime.
- **Wanted titles are in scope.** They are a profile key that the company-board and LinkedIn-search collectors use
  through `wanted_title`. The default's value is today's `ROLE_TITLE`, so the default collects exactly as today.
  - Rejected: putting search queries in the profile too. Queries belong to each source and are already saved per
    source, and one title list can't serve Google, LinkedIn and Workday searches equally.
  - Risk: under a non-data profile, the built-in example sources still search for data roles and find little that
    passes the filter. The README tells profile users to set their sources' queries.
- **Pay.**
  - What it does: a floor can apply to the top of the range (`floor_on: "highest"`). Bands are read from the bottom
    of the range. A rule built this way gives "top below the floor disqualifies, crossing scores 3.5, at or above
    scores 4.5, none is 3.5" in any currency. The default keeps `floor_on: "lowest"` and its bands, so it scores
    exactly as today.
  - Rejected: a fixed three-way rule in code. It can't express today's GBP rule (no floor, a 2.0 band with a
    penalty note), so the default couldn't stay exact.
- **Always pass.**
  - What it does: no years or pay-floor disqualifier, location and pay don't pull the score below 3.5, and
    disqualifying titles and stacks still apply.
  - Reading of the answer: disqualifiers the owner didn't name (archetype, flags, ad language) still apply, because
    only location, pay and years were named as skipped.
  - Calibration can still move a 3.5 down by up to 0.5, to MARGINAL. That still sends the job to career-ops.
    Rejected: a second exception inside `cal_apply`.
- **Flags** are shown, never scored. "Manages people" is a flag in the local profile, and the title rules do the
  disqualifying.
- **A target city with no stated work mode** scores 4.0 and is flagged "work mode not stated". This is a rule in
  the local profile (`mode: "not stated"`), not a special case in code.
- **Accepted:**
  - `max_tokens` rises from 200 to 300 for the facts call.
  - `pre_explain` wording becomes more generic.
  - The README says to change `PROFILE`, restart serve, then run `rescore`.

**Design choices**

- **The profile is JSON, read with the standard library, and keys replace the default as a whole.** Rejected: TOML
  (`tomllib` doesn't exist on older Termux Pythons), and a deep merge (it hides whether a default rule is still on).
  Cost: a profile that changes one flag must repeat all its flags. The README says so.
- **Patterns are raw regular expressions, with no `\b` added.** This is so the default can hold `ROLE_TITLE` and
  `SENIOR` verbatim. `ROLE_TITLE`'s `data (scien` would break with a trailing `\b`.
- **Unknown keys are errors.** Rejected: ignoring them silently, because a misspelled key would quietly score with
  the default.
- **Values are checked at load too.** List items must be text, `wanted_titles` and `title_disqualifiers.patterns`
  must compile, `floor_by_country` maps countries to numbers, and every `says`, `floor_reason` and band `note` is
  tried with sample `{salary}`, `{salary_max}`, `{floor}` and `{country}` values. A bad value then fails at startup
  with the usual `ValueError` naming the key, not with `re.error` or `KeyError` in the middle of a collect.
- **Older facts are adapted when read, not migrated.** `work_mode(f)` falls back to `fully_remote`, `salary_max`
  falls back to `salary_per_year`, and the default's flag fields keep today's names. Stored rows and the fixtures
  `F`/`FF` therefore score unchanged. Rejected: a data migration over `pre_facts`.
- **The default prompt changes slightly.** `fully_remote` becomes `work_mode`, and `salary_per_year`/`currency`
  become `pay_text`. Scores computed from the same facts don't change, but Gemma's answers for the same ad can
  differ a little. Rejected: keeping two prompt shapes.
- **Generic wording in `pre_explain` (accepted).**
  - "one of your target role types" is used for the top archetype score.
  - A disqualifying archetype shows its reason.
  - Any other archetype reads "a related role, not one of your targets".
  - The no-facts sentence reads: `The title contains "X", which the scoring profile treats as a senior title, so
    the server marked it a fail without running the model: its title rules skip senior roles.` The reason comes
    from the job's stored `pre_reasons`, and "senior" is that reason without a trailing "title". The last clause
    keeps the existing `job_detail` assert on "senior roles" passing unedited.
  - The "no hard disqualifiers" sentence lists the profile's flag reasons: `No hard disqualifiers (it checked for:
    no sponsorship, ...), and it asks for N years of experience.` An always-pass company adds that the score is at
    least 3.5.
  - Flags get their own sentence, `Worth checking: on-site.`
  - Stated pay that no rule covers reads `The ad states €30,000 a year, but no pay rule covers it here, so pay
    counts as a neutral 3.5/5`. A range shows both ends (`£50,000 to £70,000 a year`).
  - The weights in the sentences (35%, 25%, ...) come from the profile.
  - The location text stays exact through `says`.
- **`rescore` also drops the live calibration table.** It was fitted to scores under the old profile, and the next
  nightly `calibrate` fits a new one. It also clears `pay='{}'` misses, so ads already read with LPA pay are priced.
- **`rescore` skips any job with a `go_status`,** not only CV-ready ones. A CV that is queued or running keeps the
  verdict it was started on.
- **Bigger answers.** At 6-7 tokens/s on the phone, `max_tokens` 300 costs up to about 15 s more per job. If the
  cap is too low, the JSON is cut off, `llm_json` returns None, and `pre_evaluate` stops as if the model were down.
- **Risk for other installs.** Private `EXTRAS` modules that import `ROLE_TITLE`, `ARCHETYPES`, `FACTS_SCHEMA`,
  `ROLE` or `location_score` will break. No tracked module does. The README names the replacements.
- **Risk: rescore while serve runs.** Serve keeps the profile it started with, so the README order matters: change
  `PROFILE`, restart serve, then run `rescore`.
- **Privacy.** This note and the committed tests contain no personal values. The fixtures use made-up companies.
  The owner's titles, cities, floor and referral list live only in the git-ignored local profile.
- **Costs.** There are no paid calls, no downloads and no new dependencies. Re-scoring uses local model time only.
  See Verification.

## Test plan

These are new sections in `test_station.py`. Each assert is named for the behaviour it proves.

- **`# --- scoring profiles: loading`**
  - With no `PROFILE`, the default file is loaded.
  - A partial profile in the temp folder inherits the keys it doesn't set.
  - An unknown key, a wrongly typed key, an entry with both `disqualify` and `flag`, and a missing file each raise
    `ValueError` naming the path and the key.
  - Editing the file is picked up on the next `active()` call (the cache is keyed by mtime).
- **`# --- scoring profiles: facts`**
  - The schema's field sets for the default and example profiles.
  - The archetype enum.
  - The prompt contains each archetype id and `ask` line, and is at most 2,400 characters.
  - The example prompt doesn't mention "Dutch".
- **`# --- scoring profiles: wanted titles`**
  - Under the default, `wanted_title` agrees with today's `ROLE_TITLE` on a list of titles. The list is copied into
    the test before the constant is removed.
  - Under the example profile, `store_found` keeps a backend title and skips a data title.
- **`# --- scoring profiles: example backend profile`**
  - The fixture profile is written to the temp folder and selected with `PROFILE`. It is removed afterwards.
  - It covers the criterion 11 cases and the four pay cases of criterion 6, through `score_job` and `score_parts`
    with `{**F, ...}` facts.
  - `pre_evaluate` runs against the fake model with example-profile answers. It shows the title pre-screen
    failing an Engineering Manager role without a model call, even at an always-pass company.
  - `job_detail` and `trends_section` contain no "data/ML" and no "Dutch".
- **`# --- Indian pay`**
  - The criterion 5 table, and that "40L-60L" is read only when `cur == "INR"`.
  - `job_pay` caches an LPA result for a job in India.
- **`# --- rescore`**
  - The five-job case from criterion 9, checking the returned count.
  - `pay='{}'` is cleared, and `meta calib.live` is None afterwards.

**Faked seams:** the model (the existing fake llama-server), the filesystem (profiles in `tempfile.mkdtemp()`), and
the environment (`PROFILE`, `HOME_CITIES` set in `os.environ` and restored). There are no network calls. The
source tests reuse their existing fakes. The clock is not involved.

## Verification

1. `python test_station.py` prints all checks passed. It runs offline, at no cost.
2. `git check-ignore profiles/x.local.json profile.json` and `git ls-files profiles` (criterion 2). Free.
3. `rg -n "not_data|Dutch|data/ML|data_analyst|PERMIT_EUR|ROLE_TITLE" station.py` prints nothing (criterion 7).
   Free.
4. Owner only, on the real database:
   - Set `PROFILE=profiles/<name>.local.json` in `.env` and restart serve.
   - Run `python station.py rescore`. It prints `reset N jobs`. It is free and instant, but it throws away the
     current quick scores. Back up `station.db` first.
   - Run `python station.py collect` with the model running. It costs local model time only, about a minute per
     reset job on the phone. A few hundred jobs take several hours across 25-minute `pre_evaluate` runs, and
     salary and skills work waits behind them. `collect` also makes its usual network calls (LinkedIn pages, and
     Adzuna within its free daily cap), as any collect does.
   - Expected: Senior and Lead backend roles in the target cities show as strong or borderline.
