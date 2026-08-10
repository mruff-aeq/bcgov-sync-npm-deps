#!/usr/bin/env python3
"""
sync-npm-deps.py — brute-force version bump of package-lock.json AND package.json.

Idea (as requested):
  1. Read package-lock.json.
  2. For each target in DEPS, resolve the version: an explicit "name@1.2.3" pin is
     used as-is; a bare "name" is resolved to the npm `latest` dist-tag — the
     publisher's supported line, NOT the highest published version (a breaking
     major, e.g. a Vue 3 build of a Vue 2 component, is often published but
     deliberately kept off the tag).
  3. Major-jump guard: if a resolved version crosses a MAJOR boundary vs what the
     lock currently holds, the package is skipped with a warning unless
     --allow-major is passed (new majors may target a different framework line).
  4. Targets whose NAME already exists in the lock are BUMPED: brute-force iterate
     every package entry and overwrite the key/value pairs (version, resolved,
     integrity, and the declared dependency blocks) for every entry that matches —
     top-level AND nested. The root project's dependency references are updated
     too, and if a bumped package's NEW manifest declares dependency ranges the
     lock tree no longer satisfies, the missing entries are added (nested under
     the parent when the top-level slot holds a conflicting version).
  5. Targets missing from the lock are skipped by default; with --add they are
     ADDED: a new top-level lock entry is created from the registry manifest, the
     root project's lock dependencies gain the pin, and package.json gains the pin
     in its "dependencies" block (inserted alphabetically, formatting preserved).
     Missing runtime dependencies of an added package are added recursively so
     `npm ci` can still resolve the tree.
  6. Write both files back (minimal diff: only touched fields change).
  7. package.json bumps are anchored to the EXACT old version string, so a package
     that also appears in peerDependencies/overrides with a different range is NOT
     touched (this is how we avoid the "vue gets rewritten" trap that a plain
     `npm install` causes).

Note: this does not recompute npm's peer-dependency markers or transitive dedup,
so the result is a minimal, valid-for-`npm ci` lock but not byte-identical to what
`npm install` would regenerate. Run `npx -y npm@10 ci --dry-run` afterward; if it
reports "Missing: X" for something unrelated to your targets, that is a
pre-existing lock gap.

Usage:  python3 sync-npm-deps.py [/path/to/repo] [--add] [--allow-major]
Edit the DEPS list below. Entries may be bare names (auto-latest) or name@version pins.
"""

import json
import os
import re
import sys
import urllib.request

# ─────────────────────────── EDIT ME ───────────────────────────
DEPS = [
    "@bcrs-shared-components/action-chip",
    "@bcrs-shared-components/approval-type",
    "@bcrs-shared-components/base-address",
    "@bcrs-shared-components/breadcrumb",
    "@bcrs-shared-components/business-lookup",
    "@bcrs-shared-components/certify",
    "@bcrs-shared-components/completing-party",
    "@bcrs-shared-components/contact-info",
    "@bcrs-shared-components/correct-name",
    "@bcrs-shared-components/court-order-poa",
    "@bcrs-shared-components/date-picker",
    "@bcrs-shared-components/document-id",
    "@bcrs-shared-components/effective-date-time",
    "@bcrs-shared-components/folio-number-input",
    "@bcrs-shared-components/jurisdiction",
    "@bcrs-shared-components/limited-restoration-panel",
    "@bcrs-shared-components/nature-of-business",
    "@bcrs-shared-components/relationships-panel",
    "@bcrs-shared-components/staff-comments",
    "@bcrs-shared-components/staff-payment",
    "@bcrs-shared-components/enums",
    "@bcrs-shared-components/interfaces",
    "@bcrs-shared-components/mixins",
    "@bcrs-shared-components/services",
]
# ─────────────────────────────────────────────────────────────────

REGISTRY = "https://registry.npmjs.org"
STABLE = re.compile(r"^\d+\.\d+\.\d+$")

_packuments = {}  # name -> full registry document (cached)


def parse_spec(spec):
    """'name@1.2.3' -> (name, '1.2.3');  bare 'name' / '@scope/name' -> (name, None)."""
    at = spec.rfind("@")
    if at <= 0:
        return spec, None
    return spec[:at], spec[at + 1:]


def entry_name(path):
    """The package name a lock path refers to, e.g.
       'node_modules/@scope/x'                       -> '@scope/x'
       'node_modules/a/node_modules/@scope/x'        -> '@scope/x' """
    return path.split("node_modules/")[-1]


def fetch_packument(name):
    if name not in _packuments:
        with urllib.request.urlopen(f"{REGISTRY}/{name}") as r:
            _packuments[name] = json.load(r)
    return _packuments[name]


def ver_tuple(v):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", v)
    return tuple(int(x) for x in m.groups()) if m else None


def latest_version(name):
    """The version the npm `latest` dist-tag points at — the publisher's supported
    line. Deliberately NOT the highest published version: a breaking major (e.g. a
    Vue 3 build of a Vue 2 component) is often published but kept off the tag."""
    pack = fetch_packument(name)
    v = pack.get("dist-tags", {}).get("latest")
    if not v:
        sys.exit(f"error: no `latest` dist-tag for {name}")
    return v


def _comparator_ok(vt, comp):
    comp = comp.strip()
    if comp in ("", "*", "x", "latest"):
        return True
    if comp.startswith("^"):
        base = ver_tuple(comp[1:])
        if base is None:
            return True
        if base[0] > 0:
            return vt[0] == base[0] and vt >= base
        return vt[0] == 0 and vt[1] == base[1] and vt >= base
    if comp.startswith("~"):
        base = ver_tuple(comp[1:])
        return base is not None and vt[:2] == base[:2] and vt >= base
    for op, cmp_ in ((">=", lambda a, b: a >= b), ("<=", lambda a, b: a <= b),
                     (">", lambda a, b: a > b), ("<", lambda a, b: a < b)):
        if comp.startswith(op):
            base = ver_tuple(comp[len(op):])
            return base is not None and cmp_(vt, base)
    if comp.startswith("="):
        comp = comp[1:]
    if "x" in comp or comp.count(".") < 2:  # 1.2.x / 1.x / 1
        parts = [p for p in comp.split(".") if p and p.lower() != "x"]
        try:
            return vt[:len(parts)] == tuple(int(p) for p in parts)
        except ValueError:
            return True
    base = ver_tuple(comp)
    return base is not None and vt == base


def satisfies(version, rng):
    vt = ver_tuple(version)
    if vt is None:
        return False
    return any(all(_comparator_ok(vt, c) for c in part.split())
               for part in rng.split("||"))


def resolve_range(name, rng):
    """Highest published stable version satisfying `rng` (fallback: dist-tag latest)."""
    pack = fetch_packument(name)
    ok = [v for v in pack.get("versions", {}) if STABLE.match(v) and satisfies(v, rng)]
    if ok:
        return max(ok, key=lambda v: ver_tuple(v) or (0, 0, 0))
    return pack.get("dist-tags", {}).get("latest")


def fetch_manifest(name, version):
    m = fetch_packument(name)["versions"][version]
    return {
        "version": version,
        "resolved": m["dist"]["tarball"],
        "integrity": m["dist"]["integrity"],
        "license": m.get("license"),
        "engines": m.get("engines"),
        "dependencies": m.get("dependencies"),
        "peerDependencies": m.get("peerDependencies"),
        "optionalDependencies": m.get("optionalDependencies"),
    }


def new_lock_entry(m):
    entry = {"version": m["version"], "resolved": m["resolved"], "integrity": m["integrity"]}
    if m["license"]:
        entry["license"] = m["license"]
    for fld in ("dependencies", "engines", "peerDependencies", "optionalDependencies"):
        if m[fld]:
            entry[fld] = m[fld]
    return entry


def dep_resolvable(dep, rng, packages, from_path):
    """True if npm can resolve `dep` at a version satisfying `rng` from the package
    at `from_path` — checks nested dirs up the ancestor chain, then top level."""
    parts = from_path.split("/node_modules/")
    for i in range(len(parts), 0, -1):
        prefix = "/node_modules/".join(parts[:i])
        entry = packages.get(f"{prefix}/node_modules/{dep}")
        if entry and satisfies(entry.get("version", ""), rng):
            return True
    entry = packages.get(f"node_modules/{dep}")
    return bool(entry and satisfies(entry.get("version", ""), rng))


def add_with_transitives(name, version, packages, added_log, parent_path=None, depth=0):
    """Add a lock entry for name@version (top-level, or nested under parent_path when
    the top-level slot holds a non-matching version), then recursively add any of its
    runtime dependencies that npm couldn't otherwise resolve. Peer/optional deps are
    not auto-added — only warned about."""
    if parent_path and f"node_modules/{name}" in packages:
        path = f"{parent_path}/node_modules/{name}"
    else:
        path = f"node_modules/{name}"
    m = fetch_manifest(name, version)
    packages[path] = new_lock_entry(m)
    added_log.append((name, version, depth))
    pad = "  " * depth
    kind = "ADD" if depth == 0 else ("NEST" if "/node_modules/" in path[13:] else "ADD")
    print(f"  {pad}{kind:5} {path}@{version}  integrity={m['integrity'][:23]}...")
    for dep, rng in (m["dependencies"] or {}).items():
        if dep_resolvable(dep, rng, packages, path):
            continue
        dep_ver = resolve_range(dep, rng)
        if dep_ver is None:
            print(f"  {pad}      WARNING cannot resolve transitive {dep}@'{rng}' — add manually")
            continue
        add_with_transitives(dep, dep_ver, packages, added_log, parent_path=path, depth=depth + 1)
    for peer, rng in (m["peerDependencies"] or {}).items():
        if f"node_modules/{peer}" not in packages:
            print(f"  {pad}      note: peer '{peer}' ({rng}) not in lock — provided by app or npm will complain")


def ensure_bumped_deps(bumped_paths, packages, added_log):
    """After bumping, a package's NEW manifest may declare dependency ranges that the
    existing lock tree no longer satisfies — add the missing (possibly nested) entries."""
    for path in bumped_paths:
        entry = packages[path]
        for dep, rng in (entry.get("dependencies") or {}).items():
            if dep_resolvable(dep, rng, packages, path):
                continue
            dep_ver = resolve_range(dep, rng)
            if dep_ver is None:
                print(f"        WARNING cannot resolve {dep}@'{rng}' needed by {path} — add manually")
                continue
            add_with_transitives(dep, dep_ver, packages, added_log, parent_path=path, depth=1)


def find_block(text, key):
    """(start, end) of the value object of top-level "key": { ... } in raw JSON text."""
    m = re.search(r'"%s"\s*:\s*\{' % re.escape(key), text)
    if not m:
        return None
    i = m.end() - 1
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return i, j
    return None


def insert_package_json_dep(text, name, version):
    """Insert '"name": "version"' alphabetically into the dependencies block,
    editing raw text so the file's formatting is preserved."""
    span = find_block(text, "dependencies")
    if span is None:
        print(f"  package.json: WARNING no dependencies block — '{name}' not added")
        return text
    start, end = span
    block = text[start:end + 1]
    keys = re.findall(r'"((?:@[^"/]+/)?[^"]+)"\s*:', block)
    successor = next((k for k in sorted(set(keys) | {name}) if k > name), None)
    lines_m = re.search(r'\n(\s*)"', block)
    indent = lines_m.group(1) if lines_m else "    "
    new_line = f'{indent}"{name}": "{version}",\n'
    if successor:
        succ_m = re.search(r'(\n)(\s*)"%s"\s*:' % re.escape(successor), block)
        assert succ_m is not None
        pos = start + succ_m.start() + 1
        return text[:pos] + new_line + text[pos:]
    # name sorts last: append before closing brace, fixing the previous line's comma
    last_m = None
    for last_m in re.finditer(r'"[^"]+"\s*:\s*"[^"]*"', block):
        pass
    ins = start + last_m.end()
    return text[:ins] + f',\n{indent}"{name}": "{version}"' + text[ins:]


def bump_package_json(text, present, targets):
    """Brute-force bump the pinned version of each present target in package.json.
    Anchored on the EXACT old version string, so a package that also appears in
    peerDependencies/overrides with a different range is left untouched."""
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
    return text, bumped


def main():
    allow_major = "--allow-major" in sys.argv
    do_add = "--add" in sys.argv
    pos_args = [a for a in sys.argv[1:] if not a.startswith("--")]
    repo = os.path.abspath(pos_args[0]) if pos_args else os.getcwd()
    lock_path = os.path.join(repo, "package-lock.json")
    if not os.path.isfile(lock_path):
        sys.exit(f"error: {lock_path} not found")

    # resolve versions: explicit pin wins, bare name -> npm `latest` dist-tag
    targets = {}
    for spec in DEPS:
        name, version = parse_spec(spec)
        if version is None:
            version = latest_version(name)
            print(f"  latest {name}  ->  {version}")
        targets[name] = version

    lock = json.load(open(lock_path))
    packages = lock.get("packages", {})

    present = {entry_name(p) for p in packages} & set(targets)
    missing = set(targets) - present

    # refuse silent major jumps: a new major may target a different framework line
    for name in sorted(present):
        cur = packages.get(f"node_modules/{name}", {}).get("version")
        old_t, new_t = ver_tuple(cur or ""), ver_tuple(targets[name])
        if old_t and new_t and new_t[0] > old_t[0] and not allow_major:
            print(f"  SKIP  {name}  {cur} -> {targets[name]} is a MAJOR jump "
                  f"(check framework compat; pass --allow-major to apply)")
            present.discard(name)

    # BUMP existing entries (top-level + nested)
    touched = 0
    bumped_paths = []
    for name in sorted(present):
        m = fetch_manifest(name, targets[name])
        print(f"  BUMP  {name}@{targets[name]}  integrity={m['integrity'][:23]}...")
        for path, entry in packages.items():
            if entry_name(path) != name or path == "":
                continue
            entry["version"] = m["version"]
            entry["resolved"] = m["resolved"]
            entry["integrity"] = m["integrity"]
            for fld in ("dependencies", "peerDependencies", "optionalDependencies"):
                if m[fld]:
                    entry[fld] = m[fld]
                elif fld in entry:
                    del entry[fld]
            bumped_paths.append(path)
            touched += 1

    # ADD missing targets (plus their missing transitive runtime deps) — opt-in
    added = []
    if do_add:
        for name in sorted(missing):
            add_with_transitives(name, targets[name], packages, added)
    else:
        for name in sorted(missing):
            print(f"  SKIP  {name}  (not in package-lock.json; pass --add to insert)")
        missing = set()

    # bumped packages' NEW manifests may need dep versions the tree no longer has
    ensure_bumped_deps(bumped_paths, packages, added)

    # root project's lock references: bump existing pins, register the new ones
    root = packages.get("", {})
    for sec in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        block = root.get(sec, {})
        for name in present:
            if name in block:
                block[name] = targets[name]
    root_deps = root.setdefault("dependencies", {})
    for name in sorted(missing):
        root_deps[name] = targets[name]

    with open(lock_path, "w") as fh:
        fh.write(json.dumps(lock, indent=2, ensure_ascii=False) + "\n")
    direct_added = [n for n, _v, d in added if d == 0]
    transitive_added = [(n, v) for n, v, d in added if d > 0]
    print(f"\nlock: bumped {touched} entries across {len(present)} packages; "
          f"added {len(direct_added)} new + {len(transitive_added)} transitive.")

    # package.json: bump existing pins, insert the newly added direct deps
    pkg_path = os.path.join(repo, "package.json")
    if os.path.isfile(pkg_path):
        text = open(pkg_path).read()
        text, bumped = bump_package_json(text, present, targets)
        for name in sorted(direct_added):
            text = insert_package_json_dep(text, name, targets[name])
            print(f"  package.json: added '{name}': '{targets[name]}'")
        with open(pkg_path, "w") as fh:
            fh.write(text)
        json.loads(open(pkg_path).read())  # sanity: still valid JSON
        print(f"bumped {bumped} version(s) in package.json.")
    else:
        print("note: package.json not found — skipped.")

    print("\nNext: run  npx -y npm@10 ci --dry-run  to confirm package.json + lock are in sync.")
    print("(A 'Missing: X' for something unrelated to your targets is a pre-existing lock gap.)")


if __name__ == "__main__":
    main()
