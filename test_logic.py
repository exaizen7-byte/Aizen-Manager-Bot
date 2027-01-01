import unittest
from bot.logic import escalation, parse_args, parse_duration

class LogicTests(unittest.TestCase):
    def test_duration(self):
        self.assertEqual(parse_duration("30m"), 1800)
        for bad in ("0m", "10s", "366d", "abc"):
            with self.assertRaises(ValueError):
                parse_duration(bad)

    def test_args(self):
        self.assertEqual(parse_args("30m spam", True, True), (None, 1800, "spam"))
        self.assertEqual(parse_args("@bob ads", False, False), ("@bob", None, "ads"))
        for args, reply, timed in (("@bob", True, False), (None, False, False), ("", True, True)):
            with self.assertRaises(ValueError):
                parse_args(args, reply, timed)

    def test_escalation(self):
        self.assertIsNone(escalation(2, 3, 0))
        self.assertEqual(escalation(3, 3, 0), "mute")
        self.assertEqual(escalation(3, 3, 1), "ban")
