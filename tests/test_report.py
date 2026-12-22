"""Check the human-readable report without running the actual server."""
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch

import server4_report


class ReportTests(unittest.TestCase):
    def test_report_failure(self) -> None:
        """A failing subtest appears once in the total and blocks installation."""
        class Sample(unittest.TestCase):
            def test_login(self) -> None:
                with self.subTest(case=1):
                    self.fail("sample failure")
                with self.subTest(case=2):
                    self.fail("second failure")

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Sample)
        output = io.StringIO()
        with patch.object(unittest.defaultTestLoader, "discover", return_value=suite), redirect_stdout(output):
            self.assertEqual(server4_report.main(), 1)
        report = output.getvalue()
        self.assertIn("Konto og innlogging   0/1", report)
        self.assertIn("test_login", report)
        self.assertIn("sample failure", report)
        self.assertIn("second failure", report)
        self.assertIn("1 feilet", report)

    def test_report_skip(self) -> None:
        """Uncategorized tests are shown and skips are separate from successes."""
        class Sample(unittest.TestCase):
            def test_new_feature(self) -> None:
                print("noise from server")

            @unittest.skip("fixture unavailable")
            def test_optional(self) -> None:
                pass

        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Sample)
        output = io.StringIO()
        with patch.object(unittest.defaultTestLoader, "discover", return_value=suite), redirect_stdout(output):
            self.assertEqual(server4_report.main(), 0)
        report = output.getvalue()
        self.assertIn("test_new_feature", report)
        self.assertIn("1 bestått  |  1 hoppet over", report)
        self.assertNotIn("noise from server", report)
