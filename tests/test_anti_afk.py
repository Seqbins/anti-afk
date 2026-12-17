import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import anti_afk as a  # noqa: E402


class ParseNumber(unittest.TestCase):
    def test_accepts_valid(self):
        self.assertEqual(a.parse_number("60", "x", 1, 100), 60.0)
        self.assertEqual(a.parse_number(" 2.5 ", "x", 1, 100), 2.5)
        self.assertEqual(a.parse_number("3", "x", 0, 9, integer=True), 3)

    def test_rejects_bad(self):
        for bad in ["", "   ", "-5", "-0", "abc", "1,5", "nan", "inf", "1e999", "0", "101"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                a.parse_number(bad, "x", 1, 100)

    def test_rejects_fraction_for_integer(self):
        with self.assertRaises(ValueError):
            a.parse_number("2.5", "x", 0, 9, integer=True)


class Keys(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(a.validate_key("F15"), "f15")
        self.assertEqual(a.validate_key("W"), "w")
        self.assertEqual(a.validate_key(" "), "space")
        self.assertEqual(a.validate_key("Spacebar"), "space")
        self.assertEqual(a.validate_keys(["w", "W", "a"]), ["w", "a"])

    def test_invalid(self):
        for bad in ["", "f99", "banana", "\t", "\x07"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                a.validate_key(bad)

    def test_hotkey_clash(self):
        with self.assertRaises(ValueError):
            a.check_combination(["f8"], "f8", "f9")
        with self.assertRaises(ValueError):
            a.check_combination(["w"], "f9", "f9")
        a.check_combination(["w"], "f8", None)


class Jitter(unittest.TestCase):
    def test_never_negative_and_in_range(self):
        for base, pct, floor in [(60, 25, 0.5), (1, 90, 0.5), (0.02, 90, 0.02), (5, 0, 0.5)]:
            low = max(floor, base * (1 - pct / 100))
            high = max(floor, base * (1 + pct / 100))
            for _ in range(20_000):
                v = a.jittered(base, pct, floor)
                self.assertGreater(v, 0)
                self.assertGreaterEqual(v, low - 1e-9)
                self.assertLessEqual(v, high + 1e-9)

    def test_out_of_range_input_is_clamped(self):
        for _ in range(5_000):
            self.assertGreaterEqual(a.jittered(-10, 500, 0.5), 0.5)


class Cli(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = a.main(list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_rejects_bad_args(self):
        for argv in (["-i", "-5"], ["-i", "0"], ["-j", "95"], ["-j", "abc"], ["--hold", "-1"],
                     ["-n", "1.5"], ["-k", "nope"], ["-k", "f8"], ["--pause-key", "f9"]):
            with self.subTest(argv=argv):
                code, _, err = self.run_cli("--dry-run", *argv)
                self.assertEqual(code, 2, err)

    def test_dry_run_uses_default_key(self):
        code, out, _ = self.run_cli("--dry-run", "-i", "1", "-n", "2", "--start-delay", "0")
        self.assertEqual(code, 0)
        self.assertIn("Keys: SHIFT", out)
        self.assertEqual(out.count("Press #"), 2)
        self.assertNotIn("in -", out)


if __name__ == "__main__":
    unittest.main()
