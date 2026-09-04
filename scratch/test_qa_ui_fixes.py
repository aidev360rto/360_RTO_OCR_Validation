"""
Verification Script for QA UI & Report Optimizations
Tests text cleaner, commentary validator, and PDF logo resolution.
"""

import os
import sys
import unittest

# Add project root to path
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from utils.text_cleaner import clean_text_artifacts, filter_irrelevant_comments
from utils.commentary_validator import validate_and_reconcile_commentary, normalize_status_string


class TestQaUiFixes(unittest.TestCase):

    def test_text_cleaner_artifacts(self):
        self.assertEqual(clean_text_artifacts("MAIN: Writing skills"), "Writing skills")
        self.assertEqual(clean_text_artifacts("MAIN Reading comprehension"), "Reading comprehension")
        self.assertEqual(clean_text_artifacts("Assessment notes ., and findings"), "Assessment notes. and findings")
        self.assertEqual(clean_text_artifacts("Sentence one.Sentence two"), "Sentence one. Sentence two")
        self.assertEqual(clean_text_artifacts("Double  spaces   here"), "Double spaces here")

    def test_filter_irrelevant_comments(self):
        input_text = "As an AI, I checked this. The learner must complete Task 1.1."
        filtered = filter_irrelevant_comments(input_text)
        self.assertNotIn("As an AI", filtered)
        self.assertIn("The learner must complete Task 1.1", filtered)

    def test_normalize_status_string(self):
        self.assertEqual(normalize_status_string("fully_maps"), "Fully maps")
        self.assertEqual(normalize_status_string("partially mapped"), "Partially maps")
        self.assertEqual(normalize_status_string("does not map"), "Does not map")

    def test_commentary_reconciliation(self):
        data = {
            "validation_mapping": [
                {
                    "element": "MAIN: 1. Evaluate personal development needs",
                    "performance_criteria": [
                        {
                            "code": "1.1",
                            "criteria": "Identify impact of personal motivations ., values",
                            "assessment_instructions": {
                                "status": "Fully maps",
                                "description": "As an AI, Task 1.1 covers this criterion.",
                                "gaps": "Some gap was mentioned."
                            },
                            "marking_guide": {
                                "status": "Partially maps",
                                "description": "Detailed guide available.",
                                "gaps": "No gap"
                            }
                        }
                    ]
                }
            ],
            "foundation_skills_mapping": [
                {
                    "skill_name": "MAIN: Oral Communication",
                    "mapping_status": "fully_maps",
                    "description": "Roleplay task in Task 2.1., and Task 2.2.",
                    "gaps": ["Some old gap"],
                    "validation_notes": ["MAIN: Note 1., Note 2"]
                }
            ]
        }

        reconciled = validate_and_reconcile_commentary(data)
        
        # Check element title cleaned
        vm_elem = reconciled["validation_mapping"][0]["element"]
        self.assertFalse(vm_elem.startswith("MAIN:"))

        # Check PC 1.1 AI instructions reconciled
        ai = reconciled["validation_mapping"][0]["performance_criteria"][0]["assessment_instructions"]
        self.assertEqual(ai["status"], "Fully maps")
        self.assertEqual(ai["gaps"], "No gap identified.")
        self.assertNotIn("As an AI", ai["description"])

        # Check PC 1.1 marking guide gaps reconciled for partially maps
        mg = reconciled["validation_mapping"][0]["performance_criteria"][0]["marking_guide"]
        self.assertEqual(mg["status"], "Partially maps")
        self.assertNotEqual(mg["gaps"], "No gap")

        # Check Foundation skills MAIN prefix removed
        fs = reconciled["foundation_skills_mapping"][0]
        self.assertEqual(fs["skill_name"], "Oral Communication")
        self.assertEqual(fs["mapping_status"], "Fully maps")

    def test_template_status_badge_styles(self):
        assessment_path = os.path.join(project_root, "Templeats", "assessment.html")
        with open(assessment_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Verify badge CSS rule exists
        self.assertIn("background-color: #e3f7e9", content)
        self.assertIn("background-color: #fefce8", content)
        self.assertIn("background-color: #fef2f2", content)
        self.assertIn("print-color-adjust: exact", content)

    def test_validator_info_document_name(self):
        app_path = os.path.join(project_root, "app.py")
        with open(app_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Verify document_name is returned by /validator-info
        self.assertIn('"document_name": doc.document_name or ""', content)


if __name__ == "__main__":
    unittest.main()
