# University Timetable Planner

Python DSA project with a Tkinter desktop interface and a standard-library scheduling engine.

## Run

Open a terminal in this folder and run:

```
python desktop.py
```

On Windows, you can also double-click `Launch_GUI.bat`. Install `openpyxl` with `python -m pip install -r requirements.txt` to load the default Excel workbook and use Excel import and export. On Linux, install your distribution's Tkinter package if Python does not include it.

The desktop app loads `btech_years_2_3_offerings.xlsx` on startup. It includes the Year 2 and Year 3 offerings and their elective groups. Use **File → Load default offerings** to reload it.

To run the command-line scheduler and tests:

```
python run.py example.json
python -m unittest -v
```

## Configuration

Enter branch sizes, classroom capacities and unique courses with weekly hours and participating branches. Shared courses appear once in the input and once per lecture in the master schedule. Default student count is the sum of participating branches; optional `students` overrides this for partial enrolment. Optional `student_ids` lists identify individual cross-branch conflicts. Provide complete enrolments if such conflicts must be guaranteed. Branch-level conflicts are always enforced (conservative for electives). Default week: Monday–Friday, 9–17, lunch 12–14. A course may list `faculty`; nobody is placed in two sessions at once, whichever cohorts or years the courses belong to. Sessions are at least one hour and may be 1.5 hours (80 minutes) or longer.

## Course offerings import

**Import course offerings** reads an `.xlsx` or `.csv` file with one row per course and programme (see `offerings_template.csv`). It replaces cohorts and courses, and keeps the configured rooms, days and hours.

| Column | Use |
| --- | --- |
| Level / Program, Semester | Cohort, e.g. semester 4 Energy Engineering is `S4 EEN` |
| Course Code, Course Title / Offering | Rows with the same code and L-T-P are taught together, including across programmes and semesters |
| L, T, P | Weekly lecture, tutorial and practical hours **per group** in half-hour increments. Zero skips that activity |
| No. of students | Added up across programmes for shared courses |
| Course type | `Elective` marks the course as an elective for the programme on that row. Blank is treated as required |
| Elective group | Optional name for courses that are alternatives for this programme and semester. Use the same name on each alternative’s row. A name can be entered with `Elective` or with a blank Course type |
| Lecture groups | Total lecture sections across the shared offering. Blank gives one shared lecture section. Use the same count if you fill several rows for the offering |
| Tutorial groups per programme | Number of tutorial sections for the programme and semester on that row. Fill every row of the offering to set tutorial groups explicitly |
| Practical groups per programme | Number of lab sections for the programme and semester on that row. Fill every row of the offering to set practical groups explicitly |
| No. of groups for tutorial/Practical, Groups per programme | Older combined columns still work for a component with no explicit count. When all group columns for that component are blank, tutorials and labs use as few groups as fit the largest room |
| Offering section | Optional. Use distinct values to keep classes with the same code and L-T-P separate. Use the same value on all rows sharing a lecture |
| Faculty | Separate co-teachers with `;`. May instead be on another sheet with Course Code and Faculty columns |
| Tutorial faculty, Lab faculty | Optional; default to Faculty |
| Lecture split | Optional, e.g. `2x80` or `2+1`. Default is one-hour classes |
| Lab rooms | Optional list of rooms that suit the practical |

For example, with L–T–P of 3–1–2 and lecture, tutorial and practical group counts of 1, 2 and 3, the app schedules one lecture section with three hours per week, two tutorial sections with one hour each, and three lab sections with two hours each. Lectures and tutorials normally use one-hour meetings. A practical of up to four hours normally stays in one block. The scheduler assumes groups occupy consecutive parts of the roll list and checks for clashes even when the sections for different activities divide the cohort differently. Courses with no faculty listed are scheduled without a faculty check, and the import says which.

In **Configure → Courses**, select a course and click **Elective groups…**. Pick or type a group name separately for each cohort, or choose **(Required)**. This applies to the course’s lecture, tutorial and lab rows. Two offerings can overlap only if they are alternatives in the same group for every student cohort that would otherwise clash. For example, CSE and Energy can share a Thermodynamics lecture while CSE treats it as a General Engineering elective and Energy treats it as required. Room bookings, faculty clashes and student IDs can still block overlaps. For a cohort with no named groups, older elective flags keep their original behavior. Once a cohort has a named group, an elective without a group cannot overlap other courses for that cohort.

When generating a timetable, the scheduler prefers matching start times for compatible elective alternatives and for labs or tutorials attended by different groups of the same cohort. It still generates a timetable when some of those meetings must run separately. The bundled workbook assumes 20 students per cohort in each Humanities alternative, splitting the cohort’s 40 students between the two choices.

Click **Semester** or **Programme** in the Courses table to sort. A shared course lists all its participating semesters and programmes in the same row. The cohort timetable export gives each semester and programme combination its own sheet.

## Editing the timetable

The timetable and its grid exports use 30-minute cells. To schedule a course with three weekly hours as two meetings, select it in **Configure → Courses**, click **Split into 2 × 90 min**, then generate. Each meeting reserves three cells. For offers imported from Excel, a `2x80` lecture split also reserves two 90-minute blocks and reports 80 minutes of teaching per meeting in the exports.

Drag a class to move it to another day and time in its current room. Dragging any part of a multi-slot class moves the entire session. A blocked drop or a drop onto another class opens **Move class**, where you can choose another room, swap day, time and room with a selected class, or use **Move here and reschedule** to choose where each displaced class goes. You can also open **Move options** from a class's placement dialog. Cancel discards staged moves. **Undo** reverses the whole rearrangement in one step.

In **Move class**, choose a day and start time to see all rooms at once, with available rooms listed first. An optional date in `YYYY-MM-DD` format selects the matching weekday in the recurring timetable.

When you first generate a timetable, enter the start and end week dates. Switch between **All weeks** to edit the recurring timetable and **Selected week** to pick a dated week and edit it in isolation. In either view, click or drag a class to move it. In **Selected week**, you can also cancel an occurrence or use **Add one-off class**. Undo applies to the current view. The app checks that recurring changes work alongside week-specific edits. **Save timetable** stores both views' changes, and dated exports include them.

Use **Timetable file → Clear selected week** to empty just that week, including its one-offs. You can add new one-offs to the empty week or use **Undo** to restore it. Saved timetables and dated exports respect cleared weeks.

## Exports

**Export all** writes a new folder containing:

- `room_schedule_staff.xlsx`: a sheet per room with half-hour columns. Give a date range for a row per date. The weekly schedule repeats and each one-off appears only on its date. Leave dates blank for a single typical week. Holidays and exam weeks are not removed.
- `timetable_by_cohort.xlsx`: the grid for each cohort, with simultaneous sessions listed together in each cell.
- `faculty_schedule.xlsx`: all faculty in one filterable list, then a sheet per person.
- `faculty_csv/`: one CSV per faculty member.

The cohort and faculty exports follow the selected week, including its one-offs. To export their recurring schedules, use **Timetable file → Edit recurring classes** before exporting.

## Algorithm

1. Construct a conflict graph using sets and adjacency lists. Courses sharing a student group, a faculty member or a supplied student ID are adjacent.
2. Precompute eligible rooms by capacity and check basic feasibility bounds.
3. Maintain room occupancy, course occupancy, branch daily slots, and remaining lecture counts.
4. Compute currently legal (slot, room) pairs for each unfinished course. A min-heap prioritises smallest slot slack (legal slots minus required lectures), then fewest placements, then high graph degree and enrolment.
5. Rank candidate placements using incremental gap, daily workload, repeated-day and room-waste penalties. Assign recursively; undo on failure. Forward checking rejects courses with insufficient remaining slots.
6. Repeat with seeded random tie-breaking and retain the lowest-score valid solution. Local search tests single-lecture moves and retains only valid improvements.
7. Independently validate all hard constraints before returning a schedule.

Quality score = 5 × branch gaps + 12 × same-day repeats + 2 × daily workload squared deviation + 0.03 × unused seats. Lunch is excluded from gaps. Lower is better. This is a heuristic objective, not a proof of optimality.

## Complexity

Let C be courses, S time slots, R rooms, L total lecture occurrences, and D maximum graph degree. Graph construction uses O(C²) pair checks, plus set intersection cost. Graph storage O(C+E), excluding enrolment data. Candidate generation per search node is O(C S (D+R)) as an upper bound; heap construction O(C log C), candidate sorting O(SR log(SR)) plus scoring costs. Worst-case search is exponential, at most O((SR)^L) nodes up to constant factors; bounded in practice by the node/time budgets. Recursive state and retained candidate lists can require O(L C S R) space in a loose upper bound. Local search runs at most 400 moves. An exhausted search budget is reported separately from proved infeasibility. Time budget is checked during search; individual operations can slightly overrun it.

## Files

- scheduler.py: scheduling, scoring, validation
- desktop.py: timetable editing, branch/group/faculty/room/master views, and export
- offerings.py: course offerings sheet to configuration
- exports.py: room-wise, cohort and faculty workbooks and faculty CSVs
- run.py: standard-library CLI
- example.json: three branches, 13 unique courses, four rooms
- example_result.json: actual generated sample
- test_*.py: automated tests

The example is illustrative, not actual college data. No globally optimal schedule is guaranteed.
