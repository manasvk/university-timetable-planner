# University Timetable Planner

Python DSA project with a Tkinter desktop interface and a standard-library scheduling engine.

## Run

Open a terminal in this folder and run:

```
python desktop.py
```

On Windows, you can also double-click `Launch_GUI.bat`. No pip packages are required. On Linux, install your distribution's Tkinter package if Python does not include it.

To run the command-line scheduler and tests:

```
python run.py example.json
python -m unittest -v
```

## Configuration

Enter branch sizes, classroom capacities and unique courses with weekly hours and participating branches. Shared courses appear once in the input and once per lecture in the master schedule. Default student count is the sum of participating branches; optional `students` overrides this for partial enrolment. Optional `student_ids` lists identify individual cross-branch conflicts. Provide complete enrolments if such conflicts must be guaranteed. Branch-level conflicts are always enforced (conservative for electives). Default week: Monday–Friday, 9–17, one-hour slots, lunch 12–14. No faculty constraints or lecture blocks longer than one hour are implemented.

## Algorithm

1. Construct a conflict graph using sets and adjacency lists. Courses sharing a branch or a supplied student ID are adjacent.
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
- desktop.py: timetable editing, branch/group/room/master views, and CSV export
- run.py: standard-library CLI
- example.json: three branches, 13 unique courses, four rooms
- example_result.json: actual generated sample
- test_scheduler.py: automated tests

The example is illustrative, not actual college data. No globally optimal schedule is guaranteed.
