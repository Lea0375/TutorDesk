# TD-14, TD-15, TD-32, TD-34 (Michael)

## TD-14 Lesson roster: Present / Absent / Unmarked
- New **Attendance** tab (owner and attendance staff; billing staff get 403).
- `/attendance` lists lessons from two weeks ago to two weeks ahead, grouped by day, with progress ("1 of 20 marked").
- `/attendance/<lesson>` shows the roster. Every student starts **Unmarked**. "Mark everyone present" then change only the absent students, then **Save attendance** (one transaction).
- Unmarked is never counted as Absent (EX-3.1). If someone is still Unmarked after saving, the page says "Roster incomplete".
- Absences go straight to Christy's **Makeups** page (TD-16). Each absent row links to "Book makeup" / "View makeup".
- An absence that already has a makeup stays Absent (TD-3 foreign key), and the page shows "Linked to a makeup".
- Students booked into a lesson as a makeup appear on that lesson's roster with a "Makeup" tag.

## TD-15 Student attendance history with makeup status
- `/students/<student>/attendance` – every lesson the student was expected at, newest first, with status and the makeup for each absence (booked / completed / cancelled / pending, with date and class).
- Linked from each roster row and from the family profile.

## TD-32 Usability test helper
- Owner only: **Open practice roster** at the bottom of the Attendance page. It creates a class "Practice roster (usability test)" with 20 made-up students and a lesson today. Pressing it again clears the marks so the next tester starts fresh.

## TD-34 Fixes
- `tests/test_class_postgres.py` and `tests/test_live_places.py` used fixed November dates that are now in the past, so they started failing. They now use dates relative to today.

## Tests
- `tests/test_attendance_postgres.py` – 12 tests (TC-3.1, TC-3.2, makeup lock, roles, center isolation, history, practice roster).
- Full suite on a fresh database: all pass.
