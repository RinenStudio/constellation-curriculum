import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import feed


class FeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_bytes = feed.read(feed.ROOT / "releases/0000000001.json")
        cls.seed = feed.parse(cls.seed_bytes)

    def next_catalog(self):
        candidate = copy.deepcopy(self.seed)
        candidate["revision"] = 2
        return candidate

    def temporary_root(self, temporary):
        root = Path(temporary) / "CurriculumFeed"
        (root / "releases").mkdir(parents=True)
        (root / "releases/0000000001.json").write_bytes(self.seed_bytes)
        return root

    def test_seed_is_app_candidate_and_not_claimed_reviewed(self):
        indexed = feed.validate_catalog(self.seed)
        self.assertEqual(len(indexed), 31)
        self.assertEqual(sum(len(e["document"]["outcomes"]) for e in indexed.values()), 1294)
        self.assertTrue(all(not e["document"]["provenance"].get("reviewer") for e in indexed.values()))
        feed.load_releases()

    def test_notice_only_update_preserves_immutable_documents(self):
        candidate = self.next_catalog()
        candidate["entries"][0]["notice"] = {"status": "withdrawn", "reason": "Publisher identified an issue."}
        feed.validate_transition(self.seed, candidate)

    def test_revision_replay_and_gap_rejected(self):
        for revision in [0, 1, 3, True, 2.0]:
            with self.subTest(revision=revision), self.assertRaises(feed.InvalidFeed):
                candidate = self.next_catalog()
                candidate["revision"] = revision
                feed.validate_transition(self.seed, candidate)

    def test_publisher_or_catalog_identity_cannot_change(self):
        for key in ["publisher", "catalogID"]:
            with self.subTest(key=key), self.assertRaises(feed.InvalidFeed):
                candidate = self.next_catalog()
                candidate[key] = "other"
                feed.validate_transition(self.seed, candidate)

    def test_existing_pack_edit_or_removal_rejected(self):
        candidate = self.next_catalog()
        candidate["entries"][0]["document"]["outcomes"][0]["summary"] = "Changed"
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_transition(self.seed, candidate)
        candidate = self.next_catalog()
        candidate["entries"].pop()
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_transition(self.seed, candidate)

    def test_new_pack_requires_review_and_team_owner(self):
        candidate = self.next_catalog()
        entry = copy.deepcopy(candidate["entries"][0])
        entry["document"]["frameworkVersion"] = "9.0-reviewed-test"
        candidate["entries"].append(entry)
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_transition(self.seed, candidate)
        provenance = entry["document"]["provenance"]
        provenance.update(reviewer="Test reviewer", reviewedOn="2026-12-03")
        feed.validate_transition(self.seed, candidate)
        provenance["maintenanceOwner"] = "Some other publisher"
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_transition(self.seed, candidate)

    def test_withdrawal_cannot_be_revived(self):
        previous = self.next_catalog()
        previous["entries"][0]["notice"]["status"] = "withdrawn"
        candidate = copy.deepcopy(previous)
        candidate["revision"] = 3
        candidate["entries"][0]["notice"]["status"] = "available"
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_transition(previous, candidate)

    def test_replacement_must_be_available_and_same_framework(self):
        candidate = self.next_catalog()
        first = candidate["entries"][0]
        first["notice"].update(status="superseded", replacementID=feed.pack_id(candidate["entries"][1]["document"]))
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_catalog(candidate)
        replacement = copy.deepcopy(first)
        replacement["document"]["frameworkVersion"] = "replacement-test"
        replacement["document"]["provenance"].update(reviewer="Test reviewer", reviewedOn="2026-12-03")
        replacement["notice"] = {"status": "available", "reason": "Corrected version"}
        candidate["entries"].append(replacement)
        first["notice"]["replacementID"] = feed.pack_id(replacement["document"])
        feed.validate_transition(self.seed, candidate)

    def test_unknown_fields_duplicate_keys_and_codes_fail(self):
        with self.assertRaises(feed.InvalidFeed):
            feed.parse(b'{"revision":1,"revision":2}')
        candidate = self.next_catalog()
        candidate["secret"] = "unexpected field"
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_catalog(candidate)
        candidate = self.next_catalog()
        candidate["entries"][0]["document"]["outcomes"].append(candidate["entries"][0]["document"]["outcomes"][0])
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_catalog(candidate)

    def test_invalid_date_and_credential_url_fail(self):
        candidate = self.next_catalog()
        provenance = candidate["entries"][0]["document"]["provenance"]
        provenance["accessedOn"] = "2026-02-30"
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_catalog(candidate)
        provenance["accessedOn"] = "2026-02-28"
        provenance["sourceURL"] = "https://name:password@example.org/"
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_catalog(candidate)

    def test_size_limits_fail(self):
        with self.assertRaises(feed.InvalidFeed):
            feed.parse(b" " * (feed.MAX_BYTES + 1))
        candidate = self.next_catalog()
        candidate["entries"][0]["document"]["outcomes"][0]["summary"] = "x" * 4097
        with self.assertRaises(feed.InvalidFeed):
            feed.validate_catalog(candidate)

    def test_stage_rejects_invalid_candidate_without_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.temporary_root(temporary)
            candidate = self.next_catalog()
            candidate["entries"].pop()
            path = Path(temporary) / "export.json"
            path.write_text(json.dumps(candidate))
            with self.assertRaises(feed.InvalidFeed):
                feed.stage(path, root)
            self.assertEqual(len(list((root / "releases").iterdir())), 1)

    def test_stage_preserves_exact_bytes_and_rejects_repeat(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.temporary_root(temporary)
            path = Path(temporary) / "export.json"
            data = json.dumps(self.next_catalog(), ensure_ascii=False, indent=2).encode()
            path.write_bytes(data)
            staged = feed.stage(path, root)
            self.assertEqual(staged.read_bytes(), data)
            with self.assertRaises(feed.InvalidFeed):
                feed.stage(path, root)
            self.assertEqual(staged.read_bytes(), data)

    def test_build_only_contains_public_feed_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.temporary_root(temporary)
            (root / "private.txt").write_text("must not deploy")
            destination = Path(temporary) / "site"
            feed.build(destination, root)
            files = {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()}
            self.assertEqual(files, {"index.html", "status.json", "au-primary-v9/catalog.json", "au-primary-v9/revisions/1.json"})
            self.assertEqual((destination / "au-primary-v9/catalog.json").read_bytes(), self.seed_bytes)
            with self.assertRaises(feed.InvalidFeed):
                feed.build(destination, root)

    def test_seed_rewrite_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.temporary_root(temporary)
            path = root / "releases/0000000001.json"
            path.write_bytes(self.seed_bytes + b"\n")
            with self.assertRaises(feed.InvalidFeed):
                feed.load_releases(root)
            path.unlink()
            path.symlink_to(feed.ROOT / "releases/0000000001.json")
            with self.assertRaises(feed.InvalidFeed):
                feed.load_releases(root)

    def test_git_baseline_prevents_rewriting_later_release(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.temporary_root(temporary)
            path = Path(temporary) / "export.json"
            path.write_text(json.dumps(self.next_catalog()))
            staged = feed.stage(path, root)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=temporary, stderr=subprocess.DEVNULL, text=True).strip()
            git("init")
            git("add", "CurriculumFeed")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "fixture")
            baseline = git("rev-parse", "HEAD")
            feed.validate_git_history(baseline, root)
            staged.write_bytes(staged.read_bytes() + b"\n")
            with self.assertRaises(feed.InvalidFeed):
                feed.validate_git_history(baseline, root)


if __name__ == "__main__":
    unittest.main()
