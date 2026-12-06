import unittest

from helpers import run


class Cli(unittest.TestCase):
    def test_unknown_command_fails_with_usage(self):
        r = run("no-such-command")
        self.assertEqual(r.returncode, 2)
        self.assertIn("unknown command: no-such-command", r.stderr)

    def test_no_command_prints_usage(self):
        r = run()
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage: brain <command>", r.stderr)


if __name__ == "__main__":
    unittest.main()
