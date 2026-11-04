import unittest
from datetime import datetime, timezone
from demo import render


class AvailabilityDisplayTests(unittest.TestCase):
    def row(self, **changes):
        row = dict(class_name='Math <script>', starts_at=datetime(2026,11,5,14,tzinfo=timezone.utc),
                   capacity=20, confirmed_enrollments=18, confirmed_makeups=0,
                   available_places=2, is_full=False, is_overbooked=False, status='scheduled')
        row.update(changes)
        return row

    def test_available_and_makeup_display(self):
        self.assertIn('2 available', render([self.row()]))
        self.assertIn('1 available', render([self.row(confirmed_makeups=1, available_places=1)]))

    def test_full_and_overbooked(self):
        self.assertIn('Full', render([self.row(available_places=0, is_full=True)]))
        self.assertIn('over capacity', render([self.row(available_places=0,is_full=True,is_overbooked=True)]))

    def test_cancelled_and_held_not_shown_as_available(self):
        for status, label in [('cancelled','Cancelled'),('held','Held')]:
            page=render([self.row(status=status)])
            self.assertIn(label,page)
            self.assertNotIn('2 available',page)

    def test_empty_and_escaped_content(self):
        self.assertIn('No class sessions found',render([]))
        page=render([self.row()])
        self.assertIn('Math &lt;script&gt;',page)
        self.assertNotIn('<script>',page)
        self.assertIn('16:00',page)


if __name__ == '__main__':
    unittest.main()
