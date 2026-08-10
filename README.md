# bcgov-sync-npm-deps
A lightweight, brute-force script to simultaneously update specific package versions in both package.json and package-lock.json

This script bypasses standard `npm install` behavior to surgically inject new version strings, tarball URLs, and integrity hashes directly into your manifest files. This avoids the trap of unintended transitive dependency rewrites (like the "vue gets rewritten" issue).

---

### Quick Start
<pre>
# Step 1: Clone the repository
git clone https://github.com/mruff-aeq/bcgov-sync-npm-deps.git
cd bcgov-sync-npm-deps

# Step 2: Make the script executable
chmod +x sync-npm-deps.py

# Step 3: Run the script
python3 sync-npm-deps.py [/path/to/target/repo]
</pre>


### Features

* **Targeted Updates:** Only touches the packages you explicitly define.


* **Deep Syncing:** Updates the root dependencies and overwrites key/value pairs for every matching entry—both top-level and nested—in the `package-lock.json`.


* **Exact String Matching:** Edits `package.json` by anchoring to the exact old version string, ensuring packages that appear in `peerDependencies` or `overrides` with different ranges are left untouched.


* **Minimal Diff:** Only modified fields are changed, keeping your git diffs clean and easy to review.



---

### Usage

**1. Define your dependencies**
Open `sync-npm-deps.py` and edit the `DEPS` list near the top of the file. Entries may be explicit pins (`name@1.2.3`) or bare names, which auto-resolve to the npm `latest` dist-tag — the publisher's supported line, deliberately NOT the highest published version (a breaking major, e.g. a Vue 3 build of a Vue 2 component, is often published but kept off the tag):

```python
# ─────────────────────────── EDIT ME ───────────────────────────
DEPS = [
    "@scope/package-name@1.2.3",   # explicit pin
    "another-package"              # auto: latest dist-tag
]
# ─────────────────────────────────────────────────────────────────

```

**2. Run the script**
Execute the script using Python 3, optionally passing the path to your repository. If no path is provided, it defaults to your current working directory.

```bash
python3 sync-npm-deps.py [/path/to/repo] [--add] [--allow-major]

```

Flags:

* `--add` — packages in `DEPS` that have no entry in the lock file are inserted into both `package.json` (alphabetically, formatting preserved) and `package-lock.json`, including any transitive runtime dependencies the lock is missing. Without the flag they are skipped.
* `--allow-major` — by default a resolved version that crosses a MAJOR boundary vs the lock's current version is skipped with a warning (new majors may target a different framework line, e.g. Vue 3). Pass this flag to apply major jumps anyway.

If a bumped package's new manifest declares dependency ranges the existing lock tree no longer satisfies, the missing entries are added automatically — nested under the parent when the top-level slot holds a conflicting version.

**3. Verify the sync**
Because this script does not recompute npm's peer-dependency markers or transitive deduplication, run a dry-run of npm's clean install to confirm everything is valid:

```bash
npx -y npm@10 ci --dry-run

```

> **Note:** If npm reports "Missing: X", that indicates a pre-existing gap in your lockfile unrelated to this script's version bump.
> 
>
