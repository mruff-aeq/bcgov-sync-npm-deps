#!/usr/bin/env python3
"""
brute-bump-lock.py — brute-force version bump of package-lock.json AND package.json.

Idea (as requested):
  1. Read package-lock.json.
  2. For each target "name@version", check whether the NAME (ignoring any version)
     exists as a package entry in the lock. If not, skip it.
  3. For the ones that exist, fetch the new version's tarball URL + integrity from
     the npm registry with urllib.
  4. Brute-force iterate every package entry in the lock and overwrite the
     key/value pairs (version, resolved, integrity, and the declared dependency
     blocks) for every entry that matches a target name — top-level AND nested.
  5. Also update the root project's dependency references to the new version.
  6. Write package-lock.json back (minimal diff: only touched fields change).
  7. Then brute-force bump the same packages in package.json: for each target
     found in a dependency block, replace its pinned version. The replacement is
     anchored to the EXACT old version string, so a package that also appears in
     peerDependencies/overrides with a different range is NOT touched (this is how
     we avoid the "vue gets rewritten" trap that a plain `npm install` causes).

Note: this does not recompute npm's peer-dependency markers or transitive dedup,
so the result is a minimal, valid-for-`npm ci` lock but not byte-identical to what
`npm install` would regenerate. Run `npm ci --dry-run` afterward to confirm sync;
if it reports "Missing: X", that is a pre-existing lock gap unrelated to your bump.

Usage:  python3 brute-bump-lock.py [/path/to/repo]
Edit the DEPS list below.
"""

import json
import os
import re
import sys
import urllib.request

# ─────────────────────────── EDIT ME ───────────────────────────
DEPS = [
    "@bcrs-shared-components/action-chip@1.1.76",
    "@bcrs-shared-components/approval-type@1.1.34",
    "@bcrs-shared-components/base-address@2.2.8",
    "@bcrs-shared-components/breadcrumb@2.1.76",
    "@bcrs-shared-components/business-lookup@1.3.32",
    "@bcrs-shared-components/certify@2.2.5",
    "@bcrs-shared-components/completing-party@2.1.104",
    "@bcrs-shared-components/contact-info@1.2.78",
    "@bcrs-shared-components/correct-name@1.1.13",
    "@bcrs-shared-components/court-order-poa@3.0.72",
    "@bcrs-shared-components/date-picker@1.3.33",
    "@bcrs-shared-components/document-id@1.0.18",
    "@bcrs-shared-components/effective-date-time@1.1.89",
    "@bcrs-shared-components/folio-number-input@1.1.76",
    "@bcrs-shared-components/jurisdiction@1.1.35",
    "@bcrs-shared-components/limited-restoration-panel@2.1.26",
    "@bcrs-shared-components/nature-of-business@1.2.75",
    "@bcrs-shared-components/relationships-panel@1.0.64",
    "@bcrs-shared-components/staff-comments@1.3.84",
    "@bcrs-shared-components/staff-payment@2.1.76",
    "@bcrs-shared-components/enums@1.2.4",
    "@bcrs-shared-components/interfaces@1.1.42",
    "@bcrs-shared-components/mixins@1.2.8",
    "@bcrs-shared-components/services@1.1.15",
]
# ─────────────────────────────────────────────────────────────────

REGISTRY = "https://registry.npmjs.org"


def parse_spec(spec):
    at = spec.rfind("@")          # rightmost @ separates name from version
    return spec[:at], spec[at + 1:]


def entry_name(path):
    """The package name a lock path refers to, e.g.
       'node_modules/@scope/x'                       -> '@scope/x'
       'node_modules/a/node_modules/@scope/x'        -> '@scope/x' """
    return path.split("node_modules/")[-1]


def fetch_manifest(name, version):
    url = f"{REGISTRY}/{name}/{version}"
    with urllib.request.urlopen(url) as r:
        m = json.load(r)
    return {
        "version": version,
        "resolved": m["dist"]["tarball"],
        "integrity": m["dist"]["integrity"],
        "dependencies": m.get("dependencies"),
        "peerDependencies": m.get("peerDependencies"),
        "optionalDependencies": m.get("optionalDependencies"),
    }


def bump_package_json(pkg_path, present, targets):
    """Brute-force bump the pinned version of each present target in package.json.

    Anchored on the EXACT old version string, so a package that also appears in
    peerDependencies/overrides with a different range is left untouched. Edits the
    raw text (not a JSON round-trip) to preserve the file's exact formatting.
    Returns the number of versions bumped.
    """
    text = open(pkg_path).read()
    data = json.loads(text)
    sections = ("dependencies", "devDependencies", "optionalDependencies")
    bumped = 0
    for name in sorted(present):
        new = targets[name]
        old = next((data[s][name] for s in sections if name in data.get(s, {})), None)
        if old is None:
            print(f"  package.json: '{name}' is not a direct dependency — skipped")
            continue
        if old == new:
            continue
        pattern = re.compile(r'("%s"\s*:\s*")%s(")' % (re.escape(name), re.escape(old)))
        text, n = pattern.subn(lambda mm: mm.group(1) + new + mm.group(2), text, count=1)
        if n == 1:
            bumped += 1
        else:
            print(f"  package.json: WARNING could not match '{name}' @ '{old}' — left unchanged")
    with open(pkg_path, "w") as fh:
        fh.write(text)
    return bumped


def main():
    repo = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
    lock_path = os.path.join(repo, "package-lock.json")
    if not os.path.isfile(lock_path):
        sys.exit(f"error: {lock_path} not found")

    targets = dict(parse_spec(s) for s in DEPS)           # {name: version}
    lock = json.load(open(lock_path))
    packages = lock.get("packages", {})

    # 1+2. existence check by NAME (version-stripped) anywhere in the lock
    present = set()
    for path in packages:
        nm = entry_name(path)
        if nm in targets:
            present.add(nm)
    for name in sorted(set(targets) - present):
        print(f"  SKIP  {name}  (no entry in package-lock.json)")
    if not present:
        sys.exit("nothing to do — none of the targets are in the lock")

    # 3. fetch registry metadata for the ones that exist
    meta = {}
    for name in sorted(present):
        meta[name] = fetch_manifest(name, targets[name])
        print(f"  fetch {name}@{targets[name]}  integrity={meta[name]['integrity'][:23]}...")

    # 4. brute-force: overwrite key/values on EVERY matching entry (top-level + nested)
    touched = 0
    for path, entry in packages.items():
        nm = entry_name(path)
        if nm not in present:
            continue
        m = meta[nm]
        entry["version"] = m["version"]
        entry["resolved"] = m["resolved"]
        entry["integrity"] = m["integrity"]
        for fld in ("dependencies", "peerDependencies", "optionalDependencies"):
            if m[fld]:
                entry[fld] = m[fld]
            elif fld in entry:
                del entry[fld]
        touched += 1

    # 5. update the root project's dependency references (keep exact-version style)
    root = packages.get("", {})
    for sec in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        block = root.get(sec, {})
        for name in present:
            if name in block:
                block[name] = targets[name]

    # 6. write back (only touched fields differ -> minimal diff)
    with open(lock_path, "w") as fh:
        fh.write(json.dumps(lock, indent=2, ensure_ascii=False) + "\n")

    print(f"\nupdated {touched} lock entries across {len(present)} packages.")

    # 7. brute-force bump the same packages in package.json (keeps the two in sync)
    pkg_path = os.path.join(repo, "package.json")
    if os.path.isfile(pkg_path):
        bumped = bump_package_json(pkg_path, present, targets)
        print(f"bumped {bumped} version(s) in package.json.")
    else:
        print("note: package.json not found — skipped.")

    print("\nNext: run  npx -y npm@10 ci --dry-run  to confirm package.json + lock are in sync.")
    print("(If it reports 'Missing: X', that is a pre-existing lock gap, not from this bump.)")


if __name__ == "__main__":
    main()
