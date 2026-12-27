import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from component_updates.notifications import UpdateNotifications


FIRST = 'a' * 64
NEXT = 'b' * 64


class ComponentNotificationTests(unittest.TestCase):
    def test_automatic_checks_use_startup_delay_then_completion_time(self):
        updates = UpdateNotifications(100)
        self.assertFalse(updates.due(129.99))
        self.assertTrue(updates.due(130))
        updates.checked(137, None)
        self.assertIsNone(updates.notice(idle=True))
        self.assertFalse(updates.due(137 + 43199))
        self.assertTrue(updates.due(137 + 43200))

    def test_manual_check_bypasses_startup_and_retry_delays(self):
        updates = UpdateNotifications(0)
        self.assertTrue(updates.due(1, manual=True))
        updates.failed(2)
        self.assertTrue(updates.due(3, manual=True))
        self.assertFalse(updates.due(301))
        self.assertTrue(updates.due(302))
        self.assertTrue(updates.due(303, manual=True))
        updates.checked(304, FIRST)
        self.assertFalse(updates.due(305))
        self.assertTrue(updates.due(305, manual=True))

    def test_pending_notice_waits_for_idle_and_display_acknowledgement(self):
        updates = UpdateNotifications(0)
        updates.checked(30, FIRST)
        for busy_or_unknown in (False, None, 'unknown'):
            self.assertIsNone(updates.notice(idle=busy_or_unknown))
        self.assertEqual(updates.notice(idle=True), FIRST)
        updates.checked(60, FIRST)
        self.assertEqual(updates.notice(idle=True), FIRST)
        self.assertTrue(updates.mark_seen(FIRST))
        self.assertFalse(updates.mark_seen(FIRST))
        self.assertIsNone(updates.notice(idle=True))
        updates.checked(61, FIRST)
        self.assertIsNone(updates.notice(idle=True))

    def test_saved_dismissal_survives_restart_and_late_reply(self):
        updates = UpdateNotifications(0, seen_id=FIRST)
        updates.checked(31, FIRST)
        self.assertIsNone(updates.notice(idle=True))
        updates.checked(40, NEXT)
        self.assertFalse(updates.mark_seen(FIRST))
        self.assertEqual(updates.notice(idle=True), NEXT)
        self.assertTrue(updates.mark_seen(NEXT))
        self.assertIsNone(updates.notice(idle=True))

    def test_failed_or_empty_check_withdraws_pending_notice(self):
        updates = UpdateNotifications(0)
        updates.checked(31, FIRST)
        updates.failed(35)
        self.assertIsNone(updates.notice(idle=True))
        self.assertFalse(updates.mark_seen(FIRST))
        updates.checked(335, FIRST)
        self.assertEqual(updates.notice(idle=True), FIRST)
        updates.checked(340, None)
        self.assertIsNone(updates.notice(idle=True))

    def test_malformed_release_ids_never_produce_a_notice(self):
        for invalid in (False, 1, [], '', FIRST[:-1], FIRST + '0', FIRST.upper(), FIRST + '\n', 'z' * 64):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    UpdateNotifications(0, seen_id=invalid)
                updates = UpdateNotifications(0)
                updates.checked(30, FIRST)
                with self.assertRaises(ValueError):
                    updates.mark_seen(invalid)
                self.assertEqual(updates.notice(idle=True), FIRST)
                with self.assertRaises(ValueError):
                    updates.checked(60, invalid)
                self.assertIsNone(updates.notice(idle=True))
                self.assertEqual(updates.next_check, 360)
