import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from models.verification_gate import VerifiedCitation  # noqa: E402
from utils.bib_formatter import format_bibliography  # noqa: E402


def _citation():
    return VerifiedCitation("custody", "Doe", "Jane", "Evidence", "Press", "2020-01-01",
                            "9780306406157", "5", 2, "text")


@pytest.mark.parametrize("style", ["MLA", "APA", "CHICAGO", "IEEE", "TURABIAN"])
def test_all_form_styles_supported(style):
    assert "9780306406157" in format_bibliography([_citation()], style)


def test_unknown_style_rejected():
    with pytest.raises(ValueError):
        format_bibliography([_citation()], "BOGUS")


def test_finalize_report_package(tmp_path, monkeypatch):
    import utils.ems_override_logger as m
    monkeypatch.setattr(m, "REPORTS_DIR", tmp_path)
    tracker = m.ClinicalOverrideTracker("INC-1", "P-1")
    tracker.log_system_warning("Nitroglycerin", "DRUG_INTERACTION", "warn")
    tracker.register_medic_action("Nitroglycerin", "ADMINISTERED", "giving it")
    path = tracker.finalize_report_package()
    assert path.exists() and "NON_COMPLIANT_OVERRIDE" in path.read_text()
