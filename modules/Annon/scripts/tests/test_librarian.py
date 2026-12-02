import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
import librarian as lib  # noqa: E402


def region_file(dirpath: Path, url: str) -> None:
    (dirpath / "regions").mkdir(parents=True)
    (dirpath / "regions" / "xx.json").write_text(json.dumps({
        "region": "xx", "name": "Test", "parent": None,
        "authorities": [{"id": "a1", "citation": "T 1", "title": "t", "url": url, "topic": "t", "max_age_days": 30}],
        "rules": []}))


class OfficerFlags(unittest.TestCase):
    def setUp(self):
        self.regions = lib.load_regions()
        self.rules = lib.rules_for("us-wa", self.regions)

    def flags(self, event):
        return lib.evaluate(lib.derive(event, []), self.rules, {})

    def test_warrantless_entry_is_a_violation(self):
        f = self.flags({"ts": "2026-01-01T00:00:00Z", "action": "entry_home", "warrant": False, "camera_on": True})
        self.assertEqual({x["rule"] for x in f}, {"fed-home-entry", "wa-home-entry"})
        self.assertTrue(all(x["kind"] == "VIOLATION" for x in f))

    def test_missing_fields_are_not_documented(self):
        f = self.flags({"ts": "2026-01-01T00:00:00Z", "action": "interrogation", "custodial": True, "camera_on": True})
        self.assertEqual([(x["rule"], x["kind"]) for x in f], [("fed-miranda", "NOT_DOCUMENTED")])

    def test_lawful_entry_is_clean(self):
        e = {"ts": "t", "action": "entry_home", "warrant": True, "announced": True, "camera_on": True}
        self.assertEqual(self.flags(e), [])

    def test_non_english_subject_needs_interpreter(self):
        e = {"ts": "t", "action": "detention", "subject_language": "es", "camera_on": True}
        self.assertEqual([x["rule"] for x in self.flags(e)], ["fed-language-access"])

    def test_camera_off_interval_flags_recording(self):
        off = [{"off_at": "2026-01-01T00:00:00Z", "on_at": "2026-01-01T01:00:00Z"}]
        e = lib.derive({"ts": "2026-01-01T00:30:00Z", "action": "search"}, off)
        self.assertFalse(e["camera_on"])
        self.assertIn("trust-recording-continuity", [x["rule"] for x in lib.evaluate(e, self.rules, {})])


class LawFreshness(unittest.TestCase):
    def test_change_is_detected_and_needs_review(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            page = t / "law.html"
            page.write_text("<html><body>" + "The statute says shall. " * 20 + "</body></html>")
            region_file(t, page.as_uri())
            saved = (lib.REGIONS_DIR, lib.SNAP_DIR, lib.STATE_FILE)
            lib.REGIONS_DIR, lib.SNAP_DIR, lib.STATE_FILE = t / "regions", t / "snap", t / "state.json"
            try:
                self.assertEqual(lib.check_laws(), [])
                self.assertEqual(lib.check_laws(), [])
                page.write_text("<html><body>" + "The statute now says may. " * 20 + "</body></html>")
                self.assertTrue(any("CHANGED" in p for p in lib.check_laws()))
                state = json.loads(lib.STATE_FILE.read_text())["authorities"]["xx/a1"]
                self.assertTrue(state["needs_review"])
                page.unlink()
                self.assertTrue(any("unreachable" in p for p in lib.check_laws()))
            finally:
                lib.REGIONS_DIR, lib.SNAP_DIR, lib.STATE_FILE = saved


class LanguagePackages(unittest.TestCase):
    def test_incoming_packs_are_validated_and_installed(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "locales").mkdir()
            (t / "incoming").mkdir()
            base = {"voice": {"commands": {"secure_device": "secure"}}}
            (t / "locales" / "en.json").write_text(json.dumps(base))
            (t / "incoming" / "FR_ca.json").write_text(json.dumps({"voice": {"commands": {"secure_device": "sécuriser"}}}))
            (t / "incoming" / "bad.json").write_text(json.dumps({"voice": {"commands": {"secure_device": "<script>x</script>"}}}))
            with zipfile.ZipFile(t / "incoming" / "evil.zip", "w") as z:
                z.writestr("../../escape.json", "{}")
            saved = (lib.LOCALES, lib.INCOMING)
            lib.LOCALES, lib.INCOMING = t / "locales", t / "incoming"
            try:
                notes = lib.install_incoming(fix=True)
            finally:
                lib.LOCALES, lib.INCOMING = saved
            self.assertTrue((t / "locales" / "fr-CA.json").exists())
            self.assertFalse((t / "locales" / "bad.json").exists())
            self.assertFalse((t / "escape.json").exists())
            self.assertEqual(len(list((t / "incoming" / "rejected").glob("*.reason.txt"))), 2)
            self.assertEqual(len(notes), 3)


if __name__ == "__main__":
    unittest.main()


class MedicationTests(unittest.TestCase):
    def setUp(self):
        import librarian_meds
        self.m = librarian_meds
        self.m.FLAG_LOG = Path(tempfile.mkdtemp()) / "flags.jsonl"

    def test_brand_alias_and_class_conflict_blocks(self):
        r = self.m.check("Nitroglycerin", {"active_medications": ["Viagra 50mg"]})
        self.assertTrue(self.m.blocking(r))
        c = r["conflicts"][0]
        self.assertEqual(c["severity"], "CRITICAL")
        self.assertTrue(c["ems"] and c["patient"] and c["ems"] != c["patient"])

    def test_allergy_group_and_unknown_drug(self):
        r = self.m.check("aspirin", {"allergies": ["Salicylates"]})
        self.assertEqual(r["conflicts"][0]["kind"], "ALLERGY")
        u = self.m.check("zzzmycin", {})
        self.assertTrue(u["unchecked"])

    def test_clear_and_library_valid(self):
        self.assertFalse(self.m.check("epinephrine", {"active_medications": ["Lisinopril 10mg"]})["conflicts"])
        self.assertEqual(self.m.validate(), [])

    def test_ems_gate_uses_library(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("gate", ROOT / "modules/Annon/scripts/utils/ems_medication_checker.py")
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        gate._speak = lambda phrase: None
        self.assertFalse(gate.verify_and_authorize_medication("morphine", {"active_medications": ["Xanax"]}))
        self.assertTrue(gate.verify_and_authorize_medication("epinephrine", {"active_medications": []}))
