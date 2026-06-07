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
Open `sync-npm-deps.py` and edit the `DEPS` list near the top of the file with the target packages and their new versions:

```python
# ─────────────────────────── EDIT ME ───────────────────────────
DEPS = [
    "@scope/package-name@1.2.3",
    "another-package@4.5.6"
]
# ─────────────────────────────────────────────────────────────────

```

**2. Run the script**
Execute the script using Python 3, optionally passing the path to your repository. If no path is provided, it defaults to your current working directory.

```bash
python3 sync-npm-deps.py [/path/to/repo]

```

**3. Verify the sync**
Because this script does not recompute npm's peer-dependency markers or transitive deduplication, run a dry-run of npm's clean install to confirm everything is valid:

```bash
npx -y npm@10 ci --dry-run

```

> **Note:** If npm reports "Missing: X", that indicates a pre-existing gap in your lockfile unrelated to this script's version bump.
> 
>
