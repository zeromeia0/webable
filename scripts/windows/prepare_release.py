#!/usr/bin/env python3
"""
Everything the "generate_exe" button needs before building, so one click is enough:

1. sync with GitHub (pull --rebase if someone pushed in the meantime);
2. pick the version: keep VERSION if it has no release yet, else bump the last number
   (1.2.0 -> 1.2.1 -> ...) until it's free;
3. if update.md has no "## Current release (<version>)" section, write one from the commit
   messages since the last release (the old "Current" section becomes "Previous");
4. commit everything (git add -A, .gitignore respected; refuses files that look like secrets or
   personal data) as "Release <version>" and push it.

Prints the version on the last line. Exit code != 0 means nothing was published.

    python3 scripts/windows/prepare_release.py            # do it
    python3 scripts/windows/prepare_release.py --dry-run  # only show what would happen
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TAG_PREFIX = "Verified_Releases_"
# Never commit these, even if .gitignore misses them.
FORBIDDEN = ["*.pem", "*.key", "id_rsa*", "id_ed25519*", ".env", ".env.*", "*.db", "*.sqlite*", "*.db.backup-*",
             "data/*", "Relatorio_*.pdf", "Extract*.pdf", "Extrato*.pdf", "credentials*.json", "*.p12", "*.pfx"]
DRY = "--dry-run" in sys.argv


class Fail(Exception):
    pass


def run(*args: str, check: bool = True, capture: bool = True) -> str:
    p = subprocess.run(args, cwd=REPO, text=True, capture_output=capture)
    if check and p.returncode != 0:
        raise Fail(f"{' '.join(args[:3])} failed: {(p.stderr or p.stdout or '').strip()[-400:]}")
    return (p.stdout or "").strip()


def say(msg: str) -> None:
    print(msg, flush=True)


def short(version: str) -> str:
    return version[:-2] if version.endswith(".0") and version.count(".") == 2 else version


def release_exists(version: str) -> bool:
    tag = TAG_PREFIX + short(version)
    if subprocess.run(["gh", "release", "view", tag], cwd=REPO, capture_output=True).returncode == 0:
        return True
    return bool(run("git", "ls-remote", "--tags", "origin", f"refs/tags/{tag}", check=False))


def bump(version: str) -> str:
    parts = [int(x) for x in re.findall(r"\d+", version)[:3]] + [0, 0, 0]
    major, minor, patch = parts[:3]
    return f"{major}.{minor}.{patch + 1}"


def https_push_args(branch: str) -> list[str]:
    """Push through the gh login over HTTPS: works in a background service with no SSH agent."""
    url = run("git", "config", "--get", "remote.origin.url")
    m = re.match(r"git@github\.com:(.+?)(\.git)?$", url)
    https = f"https://github.com/{m.group(1)}.git" if m else url
    return ["git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
            "push", https, f"HEAD:refs/heads/{branch}"]


def last_release_tag() -> str | None:
    out = run("git", "describe", "--tags", "--abbrev=0", f"--match={TAG_PREFIX}*", check=False)
    return out or None


def write_notes(version: str, dirty: bool) -> bool:
    """Add a "Current release" section for this version to update.md if there isn't one."""
    path = REPO / "update.md"
    text = path.read_text(encoding="utf-8")
    s = short(version)
    if re.search(rf"^## Current release \({re.escape(s)}\)", text, re.M):
        return False
    tag = last_release_tag()
    rng = f"{tag}..HEAD" if tag else "HEAD~20..HEAD"
    subjects = [
        line for line in run("git", "log", "--no-merges", "--format=%s", rng, check=False).splitlines()
        if line and not line.startswith("Release ")
    ]
    bullets = [f"- {x}" for x in subjects[:15]] or []
    if dirty or not bullets:
        bullets.append("- Fixes and improvements.")
    section = f"## Current release ({s})\n\n" + "\n".join(bullets) + "\n\n"
    # Demote the old sections: Current -> Previous, Previous -> plain "Release".
    text = re.sub(r"^## Previous release \(", "## Release (", text, flags=re.M)
    text = re.sub(r"^## Current release \(", "## Previous release (", text, flags=re.M)
    m = re.search(r"^## ", text, re.M)
    text = text[: m.start()] + section + text[m.start():] if m else text.rstrip() + "\n\n" + section
    if not DRY:
        path.write_text(text, encoding="utf-8")
    say(f"Release notes for {s}:\n" + "\n".join(bullets))
    return True


def main() -> int:
    branch = run("git", "branch", "--show-current")
    if not branch:
        raise Fail("The repository isn't on a branch (detached HEAD). Check out main first.")
    say(f"Syncing {branch} with GitHub")
    run("git", "fetch", "-q", "origin")
    behind = run("git", "rev-list", "--count", f"HEAD..origin/{branch}", check=False) or "0"
    if behind != "0":
        say(f"GitHub has {behind} new commit(s); pulling them in")
        if not DRY:
            p = subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", branch], cwd=REPO, text=True, capture_output=True)
            if p.returncode != 0:
                subprocess.run(["git", "rebase", "--abort"], cwd=REPO, capture_output=True)
                raise Fail("Your changes conflict with what's on GitHub. Fix it by hand (git pull), then click again.")

    version = (REPO / "VERSION").read_text(encoding="utf-8").strip()
    while release_exists(version):
        version = bump(version)
    say(f"Version: {version} (release {TAG_PREFIX}{short(version)})")
    if not DRY:
        (REPO / "VERSION").write_text(version + "\n", encoding="utf-8")

    dirty = bool(run("git", "status", "--porcelain"))
    write_notes(version, dirty)

    if DRY:
        changed = run("git", "status", "--porcelain").splitlines()
        say(f"[dry run] would commit {len(changed)} changed path(s) as 'Release {version}' and push to {branch}")
        print(version)
        return 0

    run("git", "add", "-A")
    staged = run("git", "diff", "--cached", "--name-only").splitlines()
    bad = [f for f in staged if any(fnmatch.fnmatch(f, pat) or fnmatch.fnmatch(Path(f).name, pat) for pat in FORBIDDEN)]
    if bad:
        run("git", "reset", "-q")
        raise Fail("Refusing to commit files that look private: " + ", ".join(bad[:5]) + ". Add them to .gitignore, then click again.")
    if staged:
        run("git", "commit", "-q", "-m", f"Release {version}")
        say(f"Committed {len(staged)} file(s) as 'Release {version}'")
    ahead = run("git", "rev-list", "--count", f"origin/{branch}..HEAD", check=False) or "0"
    if ahead != "0":
        say(f"Pushing {ahead} commit(s) to GitHub")
        run(*https_push_args(branch))
        run("git", "fetch", "-q", "origin", check=False)  # refresh origin/<branch> so git status is accurate
    print(version)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
