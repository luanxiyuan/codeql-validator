"""Publishing hygiene: files that would be committed (`git ls-files --cached --others --exclude-standard`) must not contain identifiers of the
first scanned customer project, personal absolute paths, or secrets. See docs/publishing.md.

The forbidden words are assembled from pieces so this file does not trip its own check. Skipped when git is not available."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN_WORDS = re.compile("|".join(["ko" + "bo", "ja" + "pan", "raku" + "ten"]), re.I)          # the company / product / market of the first scanned repo
PERSONAL_PATH = re.compile(r"/Users/(?!you/|name/|\.\.\.)[A-Za-z0-9._-]+/|C:\\Users\\(?!you\\|name\\)[A-Za-z0-9._-]+\\")
SECRET = re.compile(r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}")
THIRD_PARTY = {"docs/skills/taste-skill/SKILL.md", "docs/skills/taste-skill/LICENSE"}              # verbatim upstream text, checked separately for secrets only


def committable_files():
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if (ROOT / p).is_file()]


@unittest.skipUnless(shutil.which("git") and (ROOT / ".git").exists(), "needs git and a git checkout")
class RepoHygiene(unittest.TestCase):
    def scan(self, pattern, skip_third_party=True):
        hits = []
        for rel in committable_files():
            if skip_third_party and rel in THIRD_PARTY:
                continue
            try:
                text = (ROOT / rel).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue                                                                          # binary: nothing to read
            hits += [f"{rel}:{n}: {line.strip()[:100]}" for n, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
        return hits

    def test_no_customer_or_product_names(self):
        self.assertEqual(self.scan(FORBIDDEN_WORDS), [], "customer-project identifiers must not be committed; use generic examples")

    def test_no_personal_absolute_paths(self):
        self.assertEqual(self.scan(PERSONAL_PATH), [], "use <project folder> / ~ / placeholders instead of real home directories")

    def test_no_secrets(self):
        self.assertEqual(self.scan(SECRET, skip_third_party=False), [])

    def test_nothing_huge_or_generated_would_be_committed(self):
        too_big = [f"{p} ({(ROOT / p).stat().st_size // 1024} KB)" for p in committable_files() if (ROOT / p).stat().st_size > 300 * 1024]
        self.assertEqual(too_big, [], "large files belong in Releases, not in the repository")
        generated = [p for p in committable_files() if re.search(r"(^|/)(data|dist|build|\.venv[^/]*|__pycache__)/|\.(pyc|dmg|exe|spec|pid|log)$|\.DS_Store$", p)]
        self.assertEqual(generated, [], "generated/local files must stay in .gitignore")


if __name__ == "__main__":
    unittest.main()
