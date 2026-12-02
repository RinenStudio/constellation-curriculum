#!/usr/bin/env python3
"""Validate, stage and build the public curriculum feed using only Python's stdlib."""

import argparse
import datetime
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 8 * 1024 * 1024
CATALOG_ID = "au-primary-v9"
PUBLISHER = "App curriculum publishing team"
# Revision 1 is the exact bundled review candidate, never an invented approval.
SEED_SHA256 = "df681d21285bc0dcb9397c05f8595571c712494941847c3489b55dae07a979a1"


class InvalidFeed(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise InvalidFeed(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def object_fields(value, required, optional=()):
    require(isinstance(value, dict), "Expected a JSON object.")
    require(set(required) <= value.keys() <= set(required) | set(optional),
            "Missing or unknown JSON fields.")


def text(value, limit):
    require(isinstance(value, str) and bool(value.strip()), "Text must not be empty.")
    require(len(value.encode("utf-8")) <= limit, "Text exceeds its byte limit.")
    require(not any(unicodedata.category(c) in {"Cc", "Cf"} and c not in "\n\t"
                    for c in value), "Unsupported control character.")


def identifier(value, limit):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._-]+", value)
            and len(value) <= limit, "Invalid identifier.")


def link(value):
    text(value, 2048)
    parts = urlsplit(value)
    require(parts.scheme in {"http", "https"} and bool(parts.hostname)
            and parts.username is None and parts.password is None
            and not any(c.isspace() for c in value), "Invalid source URL.")
    try:
        parts.port
    except ValueError as error:
        raise InvalidFeed("Invalid URL port.") from error


def date(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value),
            "Dates must use YYYY-MM-DD.")
    try:
        datetime.date.fromisoformat(value)
    except ValueError as error:
        raise InvalidFeed("Invalid calendar date.") from error


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON key.")
        result[key] = value
    return result


def parse(data):
    require(len(data) <= MAX_BYTES, "Catalog exceeds 8 MiB.")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=lambda _: require(False, "Invalid JSON number."))
    except (UnicodeError, ValueError, RecursionError) as error:
        raise InvalidFeed("Invalid UTF-8 JSON: " + str(error)) from error


def read(path):
    require(not path.is_symlink() and path.is_file(), "Expected a regular file: " + str(path))
    with path.open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    require(len(data) <= MAX_BYTES, "File exceeds 8 MiB.")
    return data


def pack_id(document):
    return "custom:" + document["frameworkID"] + "@" + document["frameworkVersion"]


def validate_document(document):
    object_fields(document, {"formatVersion", "frameworkID", "frameworkVersion", "title",
                             "notice", "outcomes", "provenance"}, {"sourceURL"})
    require(type(document["formatVersion"]) is int and document["formatVersion"] == 2,
            "Published packs require formatVersion 2.")
    identifier(document["frameworkID"], 96)
    identifier(document["frameworkVersion"], 40)
    text(document["title"], 256)
    text(document["notice"], 2048)
    if document.get("sourceURL") is not None:
        link(document["sourceURL"])
    require(len(json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode())
            <= 512 * 1024, "Pack exceeds 512 KiB.")
    provenance = document["provenance"]
    object_fields(provenance, {"authority", "curriculumVersion", "scope", "sourceURL",
                              "accessedOn", "licenceURL", "attribution", "wording",
                              "maintainer", "maintenanceOwner"}, {"reviewer", "reviewedOn"})
    for key in ["authority", "curriculumVersion", "scope", "maintenanceOwner"]:
        text(provenance[key], 512)
    text(provenance["attribution"], 4096)
    link(provenance["sourceURL"])
    link(provenance["licenceURL"])
    date(provenance["accessedOn"])
    require(provenance["wording"] in {"sourceText", "adapted", "original"}, "Invalid wording.")
    require(provenance["maintainer"] in {"team", "educator"}, "Invalid maintenance type.")
    require((provenance.get("reviewer") is None) == (provenance.get("reviewedOn") is None),
            "Reviewer and reviewedOn must be supplied together.")
    if provenance.get("reviewer") is not None:
        text(provenance["reviewer"], 256)
        date(provenance["reviewedOn"])
    outcomes = document["outcomes"]
    require(isinstance(outcomes, list) and 1 <= len(outcomes) <= 500,
            "Each pack requires 1–500 outcomes.")
    codes = set()
    for outcome in outcomes:
        object_fields(outcome, {"code", "summary"}, {"sourceURL", "level", "strand"})
        text(outcome["code"], 128)
        require(outcome["code"].strip() == outcome["code"]
                and not any(unicodedata.category(c) in {"Cc", "Cf"} for c in outcome["code"]),
                "Invalid outcome code.")
        require(outcome["code"] not in codes, "Duplicate outcome code.")
        codes.add(outcome["code"])
        text(outcome["summary"], 4096)
        if outcome.get("sourceURL") is not None:
            link(outcome["sourceURL"])
        for key, limit in [("level", 128), ("strand", 256)]:
            if outcome.get(key) is not None:
                text(outcome[key], limit)


def validate_catalog(catalog):
    object_fields(catalog, {"formatVersion", "catalogID", "revision", "title", "publisher", "entries"})
    require(type(catalog["formatVersion"]) is int and catalog["formatVersion"] == 1,
            "Unsupported catalog format.")
    require(catalog["catalogID"] == CATALOG_ID and catalog["publisher"] == PUBLISHER,
            "Keep the existing catalog ID and publisher; devices pin this identity.")
    require(type(catalog["revision"]) is int and 1 <= catalog["revision"] <= 1_000_000_000,
            "Revision must be a positive integer.")
    text(catalog["title"], 256)
    entries = catalog["entries"]
    require(isinstance(entries, list) and 1 <= len(entries) <= 64, "Catalog requires 1–64 packs.")
    indexed = {}
    outcome_count = 0
    for entry in entries:
        object_fields(entry, {"document", "notice"})
        validate_document(entry["document"])
        key = pack_id(entry["document"])
        require(key not in indexed, "Duplicate pack identity.")
        indexed[key] = entry
        outcome_count += len(entry["document"]["outcomes"])
        notice = entry["notice"]
        object_fields(notice, {"status", "reason"}, {"replacementID"})
        require(notice["status"] in {"available", "superseded", "withdrawn"}, "Invalid publication status.")
        text(notice["reason"], 2048)
        if notice.get("replacementID") is not None:
            text(notice["replacementID"], 256)
        require(notice["status"] != "superseded" or notice.get("replacementID") is not None,
                "Superseded entries require a replacement.")
    require(outcome_count <= 5000, "Catalog exceeds 5,000 outcomes.")
    for key, entry in indexed.items():
        replacement = entry["notice"].get("replacementID")
        if replacement is not None:
            target = indexed.get(replacement)
            require(replacement != key and target is not None
                    and target["document"]["frameworkID"] == entry["document"]["frameworkID"]
                    and target["notice"]["status"] == "available", "Invalid replacement pack.")
    return indexed


def validate_transition(previous, current):
    old, new = validate_catalog(previous), validate_catalog(current)
    require(current["revision"] == previous["revision"] + 1, "Increase the revision by exactly one.")
    for key, entry in old.items():
        require(key in new, "Published pack history cannot be removed.")
        require(entry["document"] == new[key]["document"],
                "Published packs are immutable; corrections need a new frameworkVersion.")
        require(entry["notice"]["status"] != "withdrawn" or new[key]["notice"]["status"] == "withdrawn",
                "Withdrawn packs cannot be revived.")
    for key in new.keys() - old.keys():
        provenance = new[key]["document"]["provenance"]
        require(provenance.get("reviewer") and provenance.get("reviewedOn"),
                "New pack versions need a named publisher review and date.")
        require(provenance["maintainer"] == "team" and provenance["maintenanceOwner"] == PUBLISHER,
                "New pack versions must belong to this publishing team.")


def load_releases(root=ROOT):
    folder = root / "releases"
    require(folder.is_dir() and not folder.is_symlink(), "Missing release directory.")
    paths = sorted(folder.iterdir())
    require(bool(paths), "At least one release is required.")
    result = []
    for revision, path in enumerate(paths, 1):
        require(path.name == f"{revision:010d}.json", "Release filenames must be consecutive ten-digit revisions.")
        data = read(path)
        catalog = parse(data)
        validate_catalog(catalog)
        require(catalog["revision"] == revision, "Filename and revision disagree.")
        if revision == 1:
            require(sha256(data) == SEED_SHA256, "The bundled seed release must stay byte-for-byte unchanged.")
        else:
            validate_transition(result[-1][1], catalog)
        result.append((path, catalog, data))
    return result


def validate_git_history(base, root=ROOT):
    require(re.fullmatch(r"[0-9a-f]{40}", base), "Invalid baseline commit.")
    if base == "0" * 40:
        return
    repository = root.parent
    files = subprocess.check_output(["git", "ls-tree", "-r", base, "--", "CurriculumFeed/releases"],
                                    cwd=repository, text=True)
    for row in files.splitlines():
        metadata, name = row.split("\t", 1)
        require(metadata.startswith("100644 blob "), "Previous release was not a regular file.")
        prior = subprocess.check_output(["git", "show", base + ":" + name], cwd=repository)
        require(read(repository / name) == prior, "Previously committed releases cannot be rewritten or removed.")


def stage(candidate, root=ROOT):
    releases = load_releases(root)
    data = read(candidate)
    catalog = parse(data)
    validate_transition(releases[-1][1], catalog)
    target = root / "releases" / f"{catalog['revision']:010d}.json"
    # Hard-link a complete temporary file: fail if another writer created the revision.
    descriptor, name = tempfile.mkstemp(prefix=".staging-", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o644)
        os.link(name, target)
    finally:
        os.unlink(name)
    return target


def build(destination, root=ROOT):
    releases = load_releases(root)
    require(not destination.exists(), "Build output must be a new directory.")
    destination.mkdir(parents=True)
    feed = destination / CATALOG_ID
    archive = feed / "revisions"
    archive.mkdir(parents=True)
    for _, catalog, data in releases:
        (archive / f"{catalog['revision']}.json").write_bytes(data)
    latest = releases[-1][1]
    (feed / "catalog.json").write_bytes(releases[-1][2])
    reviewed = sum(bool(entry["document"]["provenance"].get("reviewer")) for entry in latest["entries"])
    status = {
        "catalogID": CATALOG_ID, "revision": latest["revision"], "packs": len(latest["entries"]),
        "publisherReviewedPacks": reviewed,
        "releases": [{"revision": catalog["revision"], "sha256": sha256(data),
                      "path": f"{CATALOG_ID}/revisions/{catalog['revision']}.json"}
                     for _, catalog, data in releases],
    }
    (destination / "status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    history = "".join(f'<li><a href="{CATALOG_ID}/revisions/{catalog["revision"]}.json">Revision {catalog["revision"]}</a></li>'
                      for _, catalog, _ in reversed(releases))
    page = f'''<!doctype html>
<html lang="en-AU"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="Shared curriculum updates for Constellation.">
<title>Constellation curriculum updates</title>
<style>body{{font:1rem/1.6 system-ui,sans-serif;background:#f4f7fc;color:#172743;margin:0}}main{{max-width:50rem;margin:3rem auto;padding:2rem;background:white;border-radius:1rem}}h1{{line-height:1.2}}a{{color:#154cb0}}.feed{{display:block;padding:1rem;background:#eaf0fc;overflow-wrap:anywhere}}.notice{{border-left:4px solid #aa6200;padding:0 1rem}}footer{{margin-top:2rem;border-top:1px solid #ccd6e5;padding-top:1rem}}@media(max-width:40rem){{main{{margin:0;padding:1.25rem;border-radius:0}}}}</style></head>
<body><main><p>Rinen Studio · Constellation</p><h1>Curriculum updates</h1>
<p>{html.escape(latest['title'])}. Revision <strong>{latest['revision']}</strong>, {len(latest['entries'])} packs.</p>
<h2>Connect the app</h2><p>Copy the address of this JSON feed:</p>
<a class="feed" href="{CATALOG_ID}/catalog.json">Australian primary curriculum feed (JSON)</a>
<p>Open Teaching Setup → Manage Curriculum Packs → Curriculum Delivery and Maintenance.
Paste the feed address, choose <strong>Check Catalog Updates</strong>, review it and apply the update.
Install desired packs separately. Checks are manual; existing lessons keep their selected versions.</p>
<div class="notice"><p><strong>Content review:</strong> {reviewed} of {len(latest['entries'])} published versions have a named publisher review.
The initial source-derived packs are review candidates. Unreviewed packs require a named local educator review before installation.</p></div>
<h2>For maintainers</h2><p>Export a maintained catalog from the app, increase its revision and submit it to the
<a href="https://github.com/RinenStudio/constellation-curriculum/tree/main/CurriculumFeed">publishing repository</a>.
The repository guide explains validation, review and publication. Existing repository access controls publishing.</p>
<h2>Release archive</h2><ul>{history}</ul>
<footer><p>Curriculum material © ACARA 2010 to present, unless otherwise indicated.
Selected content descriptions are adapted from the <a href="https://www.australiancurriculum.edu.au/downloads/">Australian Curriculum v9.0</a>
under <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Full attribution and source details are included in each pack.
ACARA does not endorse, sponsor or approve this product or its quality.</p></footer></main></body></html>'''
    (destination / "index.html").write_text(page, encoding="utf-8")
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate")
    validate.add_argument("--base", help="Previous push or pull-request base commit SHA")
    prepare = commands.add_parser("stage")
    prepare.add_argument("candidate", type=Path)
    package = commands.add_parser("build")
    package.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "stage":
            print("Staged " + str(stage(args.candidate)))
        elif args.command == "build":
            print(json.dumps(build(args.destination), indent=2))
        else:
            releases = load_releases()
            if args.base:
                validate_git_history(args.base)
            print(f"Validated {len(releases)} immutable release(s); current revision {releases[-1][1]['revision']}.")
    except (InvalidFeed, OSError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        print("Feed validation failed: " + str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
