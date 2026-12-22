"""The scoring profile: who the quick score judges for, as data instead of rules in station.py.

PROFILE in .env names a JSON file (absolute, or relative to this folder). Its keys replace the committed default
profile's keys one by one, so a profile only lists what it changes. See "Make the scoring yours" in the README.
Doesn't import station, so station can import it.
"""
import json, os, re, textwrap

HOME = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HOME, "profiles", "uk-data-analyst.json")
FIX = "Fix it, or leave PROFILE empty in .env to use the default profile."

NUMBER = (int, float)
# Top-level keys: their type, and whether null (or []) may turn the rule off.
KEYS = {"about": (str, True), "wanted_titles": (list, True), "archetypes": (list, False),
        "title_disqualifiers": (dict, True), "max_years": (int, True), "locations": (list, True), "pay": (dict, True),
        "stacks": (list, True), "flags": (list, True), "ad_language": (dict, True), "always_pass": (list, True),
        "weights": (dict, False)}
# The fields each entry may have: (required, optional). One of ONE_OF must be given, never both.
ENTRIES = {"archetypes": ({"id": str, "label": str, "score": NUMBER}, {"hint": str, "disqualify": str}),
           "locations": ({"score": NUMBER, "says": str},
                         {"country": str, "cities": list, "near_home": bool, "mode": str, "sponsored": bool, "flag": str}),
           "stacks": ({"names": list}, {"disqualify": str, "flag": str}),
           "flags": ({"field": str, "ask": str}, {"disqualify": str, "flag": str}),
           "pay.rules": ({"currency": str, "bands": list},
                         {"floor": NUMBER, "floor_by_country": dict, "floor_on": str, "floor_reason": str}),
           "pay.rules.bands": ({"from": NUMBER, "score": NUMBER}, {"note": str})}
ONE_OF = {"stacks": ("disqualify", "flag"), "flags": ("disqualify", "flag")}
SHAPES = {"title_disqualifiers": ({"patterns": list, "reason": str}, {}),
          "pay": ({"rules": list}, {"neutral": NUMBER}),
          "ad_language": ({"words": list, "reason": str}, {}),
          "weights": ({"role": NUMBER, "pay": NUMBER, "location": NUMBER, "cv": NUMBER}, {})}
WORK_MODES = ["remote", "hybrid", "onsite", "not stated"]
# Sample values for trying the reason texts: what station fills in for {salary}, {salary_max}, {floor}, {country}.
FORMAT_WORDS = {"salary": 1, "salary_max": 1, "floor": 1, "country": "X"}

_cache = {}


def path():
    """The profile file in use: PROFILE from the environment, or the default."""
    p = os.environ.get("PROFILE") or DEFAULT_PATH
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(HOME, p))


def active():
    """The profile in use, read again only when its file changes."""
    p = path()
    try:
        key = (p, os.path.getmtime(p))
    except OSError:
        key = (p, None)  # load() says what is wrong
    if key not in _cache:
        _cache.clear()
        _cache[key] = load(p)
    return _cache[key]


def load(p):
    """Read and check a profile file and lay it over the default. ValueError names the file, the key and the fix."""
    own = _read(p)
    _check(p, own)
    if os.path.abspath(p) == os.path.abspath(DEFAULT_PATH):
        return own
    base = _read(DEFAULT_PATH)
    _check(DEFAULT_PATH, base)
    return {**base, **own}


def _read(p):
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        raise ValueError(f"Scoring profile {p} (PROFILE) doesn't exist. {FIX}") from None
    except (OSError, ValueError) as e:
        raise ValueError(f"Scoring profile {p} (PROFILE) can't be read as JSON: {e}. {FIX}") from None
    if not isinstance(data, dict):
        raise ValueError(f"Scoring profile {p} (PROFILE) must hold one JSON object of keys. {FIX}")
    return data


def _fail(p, key, problem):
    raise ValueError(f"Scoring profile {p}: key \"{key}\" {problem}. {FIX}")


def _check(p, prof):
    for key, value in prof.items():
        if key not in KEYS:
            _fail(p, key, f"is not a profile key (known keys: {', '.join(KEYS)})")
        kind, nullable = KEYS[key]
        if value is None or value == []:
            if not nullable:
                _fail(p, key, "can't be empty")
            continue
        if not isinstance(value, kind) or isinstance(value, bool) and kind is not bool:
            _fail(p, key, f"must be {kind.__name__}, not {type(value).__name__}")
        if key in SHAPES:
            _check_entry(p, key, value, *SHAPES[key])
        if key in ENTRIES:
            for i, entry in enumerate(value):
                _check_entry(p, f"{key}[{i}]", entry, *ENTRIES[key])
        if key == "pay":
            _check_pay(p, value)
    _check_lists(p, prof)
    _check_texts(p, prof)


def _check_pay(p, pay):
    for i, rule in enumerate(pay["rules"]):
        _check_entry(p, f"pay.rules[{i}]", rule, *ENTRIES["pay.rules"])
        if any(not isinstance(v, NUMBER) or isinstance(v, bool) for v in (rule.get("floor_by_country") or {}).values()):
            _fail(p, f"pay.rules[{i}].floor_by_country", "must map each country to a number")
        if rule.get("floor_on", "lowest") not in ("lowest", "highest"):
            _fail(p, f"pay.rules[{i}].floor_on", "must be \"lowest\" or \"highest\"")
        for j, band in enumerate(rule["bands"]):
            _check_entry(p, f"pay.rules[{i}].bands[{j}]", band, *ENTRIES["pay.rules.bands"])


def _check_lists(p, prof):
    """Lists that must hold text, and the patterns among them that must compile."""
    lists = {"wanted_titles": prof.get("wanted_titles"), "always_pass": prof.get("always_pass"),
             "title_disqualifiers.patterns": (prof.get("title_disqualifiers") or {}).get("patterns"),
             "ad_language.words": (prof.get("ad_language") or {}).get("words"),
             **{f"locations[{i}].cities": r.get("cities") for i, r in enumerate(prof.get("locations") or [])},
             **{f"stacks[{i}].names": r.get("names") for i, r in enumerate(prof.get("stacks") or [])}}
    for key, items in lists.items():
        if any(not isinstance(x, str) for x in items or []):
            _fail(p, key, "must be a list of text")
    for key in ("wanted_titles", "title_disqualifiers.patterns"):
        try:
            re.compile("|".join(lists[key] or []))
        except re.error as e:
            _fail(p, key, f"has a regular expression Python can't read ({e})")


def _check_texts(p, prof):
    """Reason texts are filled in with str.format: each must work with the values station supplies."""
    texts = {f"locations[{i}].says": r["says"] for i, r in enumerate(prof.get("locations") or [])}
    for i, rule in enumerate((prof.get("pay") or {}).get("rules") or []):
        texts[f"pay.rules[{i}].floor_reason"] = rule.get("floor_reason")
        texts.update({f"pay.rules[{i}].bands[{j}].note": b.get("note") for j, b in enumerate(rule["bands"])})
    for key, text in texts.items():
        try:
            (text or "").format(**FORMAT_WORDS)
        except (KeyError, ValueError, IndexError, AttributeError) as e:
            _fail(p, key, f"can't be filled in ({type(e).__name__}: {e}); it may use {{salary}}, {{salary_max}}, "
                          "{floor} and {country}")


def _check_entry(p, key, entry, required, optional):
    if not isinstance(entry, dict):
        _fail(p, key, f"must be an object, not {type(entry).__name__}")
    for field, value in entry.items():
        kind = required.get(field) or optional.get(field)
        if kind is None:
            _fail(p, f"{key}.{field}", f"is not allowed here (allowed: {', '.join([*required, *optional])})")
        if value is not None and (not isinstance(value, kind) or isinstance(value, bool) and kind is not bool):
            _fail(p, f"{key}.{field}", "has the wrong type")
    for field in required:
        if entry.get(field) is None:
            _fail(p, f"{key}.{field}", "is missing")
    group = ONE_OF.get(key.split("[")[0])
    if group and sum(entry.get(x) is not None for x in group) != 1:
        _fail(p, key, f"needs exactly one of {' or '.join(group)}")


def archetype(prof, archetype_id):
    return next((a for a in prof["archetypes"] if a["id"] == archetype_id), None)


def asks_sponsorship(prof):
    return any(rule.get("sponsored") for rule in prof["locations"] or [])


def facts_schema(prof):
    """The JSON schema of the facts the model fills in for one ad."""
    props = {"archetype": {"enum": [a["id"] for a in prof["archetypes"]]},
             "years_required": {"type": "integer", "minimum": 0, "maximum": 30},
             **{fl["field"]: {"type": "boolean"} for fl in prof["flags"] or []},
             "work_mode": {"enum": WORK_MODES}, "high_travel": {"type": "boolean"},
             "pay_text": {"type": "string", "maxLength": 60}}
    if prof["stacks"]:
        props["primary_stack"] = {"type": "array", "maxItems": 3, "items": {"type": "string", "maxLength": 20}}
    if asks_sponsorship(prof):
        props["sponsors_visa"] = {"type": "boolean"}
    props.update(cv_match={"type": "integer", "minimum": 1, "maximum": 5},
                 missing_tools={"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 30}})
    return {"type": "object", "required": list(props), "properties": props}


def facts_prompt(prof):
    """The system prompt for the facts call; {candidate} is filled in by the caller."""
    kinds = ", ".join(f"{a['id']} ({a['hint']})" if a.get("hint") else a["id"] for a in prof["archetypes"])
    lines = [f"- archetype: {kinds}",
             "- years_required: minimum years of experience the ad asks for, 0 if not stated",
             *(f"- {fl['field']}: {fl['ask']}" for fl in prof["flags"] or []),
             "- work_mode: remote (fully remote), hybrid, onsite, or not stated",
             "- high_travel: true if travel is over 25% of the time",
             "- pay_text: the pay exactly as the ad writes it (up to 60 characters), empty if none"]
    if prof["stacks"]:
        lines.append("- primary_stack: up to 3 languages or frameworks the role is mainly built on, as bare names")
    if asks_sponsorship(prof):
        lines.append("- sponsors_visa: true only if the ad says it offers visa sponsorship")
    lines += ["- cv_match: 1-5, how well the candidate's skills cover the ad's must-haves (5 = nearly all, 1 = almost none)",
              "- missing_tools: up to 4 technologies the ad requires that are not in the candidate's skill list, as bare "
              "names (e.g. \"Spark\", \"dbt\", \"Tableau\", \"AWS\"). Only tools, languages and platforms: never degrees, "
              "years, visas, languages spoken or work arrangements. Empty list if none."]
    fields = "\n".join(textwrap.fill(x, 116, subsequent_indent="  ") for x in lines)
    return ("You read one job ad for this candidate and fill in facts about it. Answer only from the ad.\n\n"
            "Candidate: {candidate}\n\nFields:\n" + fields)
