# TutorDesk live demo script (about 4 minutes)

## The day before
1. Open the app link. It sleeps after 15 minutes without visitors, so open it **one minute before class** too.
2. Sign in as Maya → **Staff** → create a second account with role **Attendance staff** (e.g. `karim`). This is the account for the second phone and for the professor.
3. **Classes → Manage classes → Create class**, from the **General Sciences** template:
   - Name `Demo – Last seat`, Monday 16:00–18:00, first week next Monday, **Maximum students: 1**.
4. Create a second class from **Life Sciences** with **20** seats. This one is for Demo A.
5. Practise both demos once, then delete the practice enrollments by creating fresh demo classes (enrollments cannot be deleted from the screens).

## Demo A: live places across devices (FR-3, NF-7), 1 minute
- **Laptop on the projector:** signed in as Maya → **Classes**. Point at "20 available" and the green **Live** dot.
- **Phone (professor, signed in as karim):** **Enrollment** → fill in a student → choose the Life Sciences session → **Confirm enrollment**.
- **Say:** "Watch the laptop. Nobody touches it." Within about 3 seconds every session of that class shows **19 available**, highlighted in yellow.
- **If asked how:** "The Classes page asks the server every 3 seconds for the current places. They're calculated from confirmed enrollments and makeups, the same rule as everywhere else, so every screen agrees."

## Demo B: the last-seat race (FR-4, TC-1.3), 2 minutes
- **Two phones**, one signed in as maya and one as karim. Both open **Enrollment** and fill in a different student, choosing the **Demo – Last seat** session (1 place). **Don't press Confirm yet.**
- **Say:** "One seat left, two staff members, at the same moment."
- Count **3 – 2 – 1** and both press **Confirm enrollment** together.
- **Result:** one phone shows the enrollment receipt; the other shows **"This class is full. Another enrollment took the last place."** The laptop's Classes page shows **Full**.
- **If asked how:** "When a booking is confirmed, the database locks that class and counts again inside the same transaction. The second request waits, recounts, finds 1 of 1 taken, and is rejected. We tested this with two requests sent at exactly the same time: one always wins and one is always rejected."

## If something goes wrong
- Both phones succeed: you chose a class with more than 1 seat. Check that the session shows "1 available" before starting.
- The page is slow the first time: the free server was asleep. Reload once.
