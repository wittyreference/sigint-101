#!/usr/bin/env python3
# ABOUTME: Checks one research-review stage's JSON: the hard level (one JSON document, the stage schema, no usage
# ABOUTME: field) decides whether the stage gets a repair run; the soft level only flags, for the scorecard.
"""Validate a research-review stage file against the stage schema and the routine's consistency rules.

Usage:
  research-review-validate.py <stage.json> [--stage NAME] [--claims claims.json] [--schema schema.json] [--json]
  research-review-validate.py --rules

Exit 0: no hard failure; soft flags may be printed. Exit 1: a hard failure, the only result that sends a stage to
its repair run. Exit 2: a usage error, a schema or claims file that cannot be read, or a schema keyword this
validator does not implement. That is the caller's problem, never the seat's.

The schema check is a small interpreter of the keywords the stage schema uses, so it needs no package; a schema that
uses any other keyword stops the run rather than going unchecked. Text a seat wrote reaches the output only as JSON,
escaped, so a control character in it never reaches a terminal or a scorecard raw.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA = ROOT / ".claude" / "schemas" / "research-stage.schema.json"

STAGES = ("disprover", "bolsterer", "assessor", "reviewer")
STAGE_VERDICTS = {
    "disprover": ("refuted-some", "nothing-refuted"),
    "bolsterer": ("undersold-some", "nothing-undersold"),
    "assessor": ("holds", "holds-with-changes", "does-not-hold"),
    "reviewer": ("holds", "holds-with-changes", "does-not-hold"),
}
EMPTY_VERDICTS = {"nothing-refuted", "nothing-undersold", "holds"}
CHANGING_RULINGS = ("revise", "remove", "add")

HARD_RULES = [
    ("json", "The file is one JSON document in UTF-8 (a byte-order mark is allowed), with no key given twice and no NaN or Infinity."),
    ("schema", "It matches the stage schema: every field present, no field the schema does not name, each value of its type, in its enum and in its range, and at most three notes."),
    ("no-usage", "No key anywhere names a cost, a spend in usd or a token count."),
]
SOFT_RULES = [
    ("stage", "The stage field names the stage the brief gave (checked with --stage)."),
    ("ten", "A score of 10 carries no finding and no ruling that revises, removes or adds, and lists at least one check."),
    ("below-ten", "A score below 10 is carried by at least one finding, or by an assessor's ruling that revises, removes or adds; Notes do not carry a score."),
    ("score-band", "A score of 8 or 9 carries no finding, and no assessor's ruling, that changes a conclusion; a score of 7 or less carries at least one."),
    ("verdict-stage", "The verdict word is one of the stage's own: disprover refuted-some or nothing-refuted; bolsterer undersold-some or nothing-undersold; assessor and reviewer holds, holds-with-changes or does-not-hold."),
    ("verdict-findings", "A nothing-refuted, nothing-undersold or holds verdict has no findings and no assessor's ruling that revises, removes or adds; refuted-some, undersold-some, holds-with-changes and does-not-hold have at least one of either, and does-not-hold at least one that changes a conclusion."),
    ("no-notes", "no_notes is true exactly when findings and notes are both empty."),
    ("finding-cited", "Every finding quotes the words it is about and carries at least one piece of evidence."),
    ("evidence", "Evidence from a source names the http or https url you opened and the date you opened it; evidence from an input names the input."),
    ("finding-ids", "Finding ids are unique within the stage."),
    ("targets", "Every finding and ruling targets a claim, unit or source id in claims.json, or new or whole; every source check names a source id there (checked with --claims)."),
    ("snippet", "A source check whose method is search-snippet reports could-not-reach: a snippet is not a page you opened."),
    ("rulings", "Only the assessor gives rulings, and a ruling that revises, removes or adds carries its edit."),
]

USAGE_KEY_RE = re.compile(r"cost|usd|token", re.IGNORECASE)
SUPPORTED_KEYWORDS = {
    "title", "description", "type", "enum", "properties", "required", "additionalProperties",
    "items", "minimum", "maximum", "minItems", "maxItems",
}
TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


class UsageError(Exception):
    """The caller's problem: exit 2."""


def show(value):
    """Seat-written text as escaped JSON on one line, clipped."""
    text = json.dumps(value, ensure_ascii=True)
    return text if len(text) <= 80 else text[:77] + "..."


KIND_NAMES = (
    ("null", "null"), ("boolean", "a boolean"), ("integer", "an integer"), ("number", "a number"),
    ("string", "a string"), ("array", "an array"), ("object", "an object"),
)


def kind_of(value):
    for name, words in KIND_NAMES:
        if TYPE_CHECKS[name](value):
            return words
    return "an unknown value"


def path_key(where, key):
    return f"{where}.{key}" if re.fullmatch(r"[A-Za-z0-9_]+", key) else f"{where}[{show(key)}]"


def load_json(path):
    """One JSON document: no key given twice, no NaN, Infinity or overflowing number."""
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig")

    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError(f"the key {show(key)} is given twice")
            obj[key] = value
        return obj

    def constant(name):
        raise ValueError(f"{name} is not JSON")

    def number(literal):
        value = float(literal)
        if not math.isfinite(value):
            raise ValueError(f"the number {literal[:20]} overflows")
        return value

    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_float=number)


def check_keywords(node, where):
    if not isinstance(node, dict):
        raise UsageError(f"the schema at {where} is not an object")
    for key in node:
        if key not in SUPPORTED_KEYWORDS:
            raise UsageError(f"the schema uses {key} at {where}, which this validator does not implement")
    types = node.get("type")
    for name in types if isinstance(types, list) else ([types] if types is not None else []):
        if name not in TYPE_CHECKS:
            raise UsageError(f"the schema names the type {name} at {where}, which this validator does not implement")
    if "additionalProperties" in node and node["additionalProperties"] is not False:
        raise UsageError(f"the schema's additionalProperties at {where} is not false")
    for name, sub in node.get("properties", {}).items():
        check_keywords(sub, f"{where}.properties.{name}")
    if "items" in node:
        check_keywords(node["items"], f"{where}.items")


def load_schema(path):
    try:
        schema = load_json(path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise UsageError(f"cannot read the schema {path}: {exc}")
    check_keywords(schema, "$")
    return schema


def load_claims(path):
    try:
        data = load_json(path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise UsageError(f"cannot read the claims file {path}: {exc}")
    if not isinstance(data, dict):
        raise UsageError(f"the claims file {path} is not a JSON object")
    lists = [k for k in ("claims", "units", "sources") if k in data]
    if not lists:
        raise UsageError(f"the claims file {path} has no claims, units or sources list")
    all_ids, source_ids = set(), set()
    for name in lists:
        if not isinstance(data[name], list):
            raise UsageError(f"the claims file's {name} is not a list")
        for item in data[name]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise UsageError(f"an entry of the claims file's {name} has no string id")
            all_ids.add(item["id"])
            if name == "sources":
                source_ids.add(item["id"])
    return {"all": all_ids, "sources": source_ids}


def validate(value, schema, where, errors):
    types = schema.get("type")
    if types is not None:
        wanted = types if isinstance(types, list) else [types]
        if not any(TYPE_CHECKS[t](value) for t in wanted):
            errors.append((where, f"is {kind_of(value)}, the schema wants {' or '.join(wanted)}"))
            return
    if "enum" in schema and not any(type(value) is type(e) and value == e for e in schema["enum"]):
        errors.append((where, f"{show(value)} is not one of {', '.join(json.dumps(e) for e in schema['enum'])}"))
    if TYPE_CHECKS["number"](value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append((where, f"{value} is below the minimum {schema['minimum']}"))
        if "maximum" in schema and value > schema["maximum"]:
            errors.append((where, f"{value} is above the maximum {schema['maximum']}"))
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append((where, f"the field {show(name)} is missing"))
        for key, sub in value.items():
            if key in props:
                validate(sub, props[key], path_key(where, key), errors)
            elif schema.get("additionalProperties") is False:
                errors.append((where, f"a field the schema does not name: {show(key)}"))
    if isinstance(value, list):
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append((where, f"{len(value)} items, at most {schema['maxItems']}"))
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append((where, f"{len(value)} items, at least {schema['minItems']}"))
        if "items" in schema:
            for i, item in enumerate(value):
                validate(item, schema["items"], f"{where}[{i}]", errors)


def usage_keys(value, where, found):
    if isinstance(value, dict):
        for key, sub in value.items():
            here = path_key(where, key)
            if USAGE_KEY_RE.search(key):
                found.append((here, f"the key {show(key)} names a usage figure"))
            usage_keys(sub, here, found)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            usage_keys(item, f"{where}[{i}]", found)


def soft_checks(doc, stage_arg, ids):
    flags = []

    def flag(rule, where, message):
        flags.append({"rule": rule, "where": where, "message": message})

    stage = stage_arg or doc.get("stage")
    score = doc.get("score")
    verdict = doc.get("verdict")
    findings = doc.get("findings") or []
    notes = doc.get("notes") or []
    checks = doc.get("checks") or []
    rulings = doc.get("rulings") or []
    source_checks = doc.get("source_checks") or []
    conclusion = [f for f in findings if f.get("severity") == "changes-conclusion"]
    changing = [r for r in rulings if r.get("ruling") in CHANGING_RULINGS]
    whole = isinstance(score, int) and not isinstance(score, bool)
    # The assessor expresses each change as a ruling, so its rulings that revise, remove or add carry a score and a
    # verdict as findings do, and one marked as changing a conclusion counts as a finding that changes one. Any
    # other stage's rulings carry nothing: the rulings rule flags them.
    ruled = changing if stage == "assessor" else []
    carriers = findings + ruled
    conclusion_carriers = conclusion + [r for r in ruled if r.get("changes_conclusion") is True]
    what = "finding(s) or ruling(s)" if stage == "assessor" else "finding(s)"
    nothing = "no finding and no ruling that revises, removes or adds" if stage == "assessor" else "no finding"

    if stage_arg and doc.get("stage") != stage_arg:
        flag("stage", "$.stage", f"{show(doc.get('stage'))}, the brief gave {stage_arg}")

    if score == 10 and whole:
        if findings:
            flag("ten", "$.score", f"a 10 beside {len(findings)} finding(s)")
        if changing:
            flag("ten", "$.score", f"a 10 beside {len(changing)} ruling(s) that revise, remove or add")
        if not checks:
            flag("ten", "$.checks", "a 10 that lists no check")
    if whole and score < 10 and not carriers:
        flag("below-ten", "$.score", f"a {score} with {nothing}" + (" (Notes do not carry a score)" if notes else ""))
    if whole and score in (8, 9) and conclusion_carriers:
        flag("score-band", "$.score", f"a {score} beside {len(conclusion_carriers)} {what} that change a conclusion")
    if whole and score <= 7 and carriers and not conclusion_carriers:
        flag("score-band", "$.score", f"a {score} whose {what} change only details")

    allowed = STAGE_VERDICTS.get(stage)
    if allowed and verdict not in allowed:
        flag("verdict-stage", "$.verdict", f"{show(verdict)} is not a {stage} word ({' or '.join(allowed)})")
    if verdict in EMPTY_VERDICTS and carriers:
        flag("verdict-findings", "$.verdict", f"{verdict} beside {len(carriers)} {what}")
    elif isinstance(verdict, str) and verdict not in EMPTY_VERDICTS and not carriers:
        flag("verdict-findings", "$.verdict", f"{show(verdict)} with {nothing}")
    if verdict == "does-not-hold" and carriers and not conclusion_carriers:
        one = "finding or ruling" if stage == "assessor" else "finding"
        flag("verdict-findings", "$.verdict", f"does-not-hold with no {one} that changes a conclusion")

    empty = not findings and not notes
    if doc.get("no_notes") is True and not empty:
        flag("no-notes", "$.no_notes", f"true beside {len(findings)} finding(s) and {len(notes)} note(s)")
    if doc.get("no_notes") is False and empty:
        flag("no-notes", "$.no_notes", "false with no finding and no note")

    seen = set()
    for i, finding in enumerate(findings):
        where = f"$.findings[{i}]"
        if not str(finding.get("quote") or "").strip():
            flag("finding-cited", f"{where}.quote", "quotes nothing")
        evidence = finding.get("evidence") or []
        if not evidence:
            flag("finding-cited", f"{where}.evidence", "no evidence")
        for j, item in enumerate(evidence):
            here = f"{where}.evidence[{j}]"
            if item.get("kind") == "source":
                url = item.get("url")
                if not isinstance(url, str) or not re.match(r"https?://\S", url, re.IGNORECASE):
                    flag("evidence", f"{here}.url", "source evidence without an http or https url")
                if not str(item.get("accessed") or "").strip():
                    flag("evidence", f"{here}.accessed", "source evidence without the date it was opened")
            elif item.get("kind") == "input" and not str(item.get("input_ref") or "").strip():
                flag("evidence", f"{here}.input_ref", "input evidence that names no input")
        fid = finding.get("id")
        if fid in seen:
            flag("finding-ids", f"{where}.id", f"{show(fid)} is used twice")
        seen.add(fid)

    if ids is not None:
        targets = ids["all"] | {"new", "whole"}
        for name, items in (("findings", findings), ("rulings", rulings)):
            for i, item in enumerate(items):
                if item.get("target") not in targets:
                    flag("targets", f"$.{name}[{i}].target", f"{show(item.get('target'))} is not in claims.json")
        for i, check in enumerate(source_checks):
            if check.get("source_id") not in ids["sources"]:
                flag("targets", f"$.source_checks[{i}].source_id", f"{show(check.get('source_id'))} is not a source in claims.json")

    for i, check in enumerate(source_checks):
        if check.get("method") == "search-snippet" and check.get("result") != "could-not-reach":
            flag("snippet", f"$.source_checks[{i}].result", f"a search snippet reported as {show(check.get('result'))}")

    if rulings and stage != "assessor":
        flag("rulings", "$.rulings", f"{len(rulings)} ruling(s) from a {stage}")
    for i, ruling in enumerate(rulings):
        if ruling.get("ruling") in CHANGING_RULINGS and not str(ruling.get("edit") or "").strip():
            flag("rulings", f"$.rulings[{i}].edit", f"a {ruling.get('ruling')} ruling with no edit")
    return flags


def run(args):
    schema = load_schema(args.schema)
    ids = load_claims(args.claims) if args.claims else None
    hard = []
    try:
        doc = load_json(args.stage_file)
    except OSError as exc:
        hard.append({"rule": "json", "where": "$", "message": f"cannot read the file: {exc.strerror or exc}"})
        doc = None
    except UnicodeDecodeError:
        hard.append({"rule": "json", "where": "$", "message": "the file is not UTF-8"})
        doc = None
    except ValueError as exc:
        hard.append({"rule": "json", "where": "$", "message": f"the file is not one JSON document ({exc})"})
        doc = None
    soft = []
    if doc is not None:
        errors = []
        validate(doc, schema, "$", errors)
        hard += [{"rule": "schema", "where": w, "message": m} for w, m in errors]
        found = []
        usage_keys(doc, "$", found)
        hard += [{"rule": "no-usage", "where": w, "message": m} for w, m in found]
        if not hard:
            soft = soft_checks(doc, args.stage, ids)
    return {
        "file": str(args.stage_file),
        "stage": doc.get("stage") if isinstance(doc, dict) and isinstance(doc.get("stage"), str) else None,
        "valid": not hard,
        "hard": hard,
        "soft": soft,
        "targets_checked": ids is not None,
    }


def main(argv):
    parser = argparse.ArgumentParser(description="Validate a research-review stage file.")
    parser.add_argument("stage_file", nargs="?")
    parser.add_argument("--stage", choices=STAGES, help="the stage the brief gave")
    parser.add_argument("--claims", help="the run's claims.json, to check targets")
    parser.add_argument("--schema", default=str(DEFAULT_SCHEMA), help="the stage schema (default: the shipped one)")
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of lines")
    parser.add_argument("--rules", action="store_true", help="print the hard and soft rules and exit")
    args = parser.parse_args(argv)
    if args.rules:
        for rule, text in HARD_RULES:
            print(f"hard {rule}: {text}")
        for rule, text in SOFT_RULES:
            print(f"soft {rule}: {text}")
        return 0
    if not args.stage_file:
        parser.error("name the stage file")
    try:
        result = run(args)
    except UsageError as exc:
        print(f"research-review-validate: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=True))
    else:
        for item in result["hard"]:
            print(f"HARD {item['rule']} {item['where']}: {item['message']}")
        for item in result["soft"]:
            print(f"SOFT {item['rule']} {item['where']}: {item['message']}")
        if not result["targets_checked"] and result["valid"]:
            print("INFO targets not checked: no --claims file")
        print(f"RESULT hard={len(result['hard'])} soft={len(result['soft'])}")
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
