"""Date-specific additions to a recurring weekly timetable."""

from datetime import date, timedelta

from editing import ScheduleEditor
from scheduler import DAYS

WEEKDAYS = (*DAYS, 'Saturday', 'Sunday')


def monday(day):
    return day - timedelta(days=day.weekday())


def date_for_day(week, day):
    day = day.casefold()
    for i, weekday in enumerate(WEEKDAYS):
        if day in (weekday.casefold(), weekday[:3].casefold()):
            return week + timedelta(days=i)
    raise ValueError(f'Cannot match "{day}" to a calendar weekday.')


def week_schedule(config, schedule, week, one_offs, semester=(None, None), *, cleared_weeks=()):
    """Build the schedule displayed in one calendar week without changing the base."""
    start, end = semester
    dates = {day: date_for_day(week, day) for day in config.get('days', DAYS)}
    active = {day: stamp.isoformat() for day, stamp in dates.items()
              if (start is None or stamp >= start) and (end is None or stamp <= end)}
    days_by_date = {stamp: day for day, stamp in active.items()}
    courses = list(config['courses'])
    placements = ([] if week in cleared_weeks else
                  [dict(a, date=active[a['day']]) for a in schedule if a['day'] in active])
    for event in one_offs:
        stamp = date.fromisoformat(event['date'])
        if monday(stamp) != week:
            continue
        if event['date'] not in days_by_date:
            raise ValueError(f'{event["date"]} is outside the configured teaching days or semester.')
        course = event['course']
        if course['hours'] != course.get('duration', 1):
            raise ValueError(f'{course["name"]} must have exactly one meeting.')
        courses.append(course)
        placements.append(dict(course=course['name'], day=days_by_date[event['date']],
                               hour=event['hour'], room=event['room'], date=event['date'], one_off=True))
    return dict(config, courses=courses, calendar_days=active), placements


def check_one_offs(config, schedule, one_offs, semester, *, cleared_weeks=()):
    weeks = sorted({monday(date.fromisoformat(event['date'])) for event in one_offs})
    for week in weeks:
        try:
            weekly_config, placements = week_schedule(config, schedule, week, one_offs, semester,
                                                      cleared_weeks=cleared_weeks)
            draft = ScheduleEditor(weekly_config, [a for a in placements if not a.get('one_off')])
            for meeting in placements:
                if meeting.get('one_off'):
                    draft.place(meeting['course'], meeting['day'], meeting['hour'], meeting['room'])
        except ValueError as error:
            raise ValueError(f'Week of {week.isoformat()}: {error}') from error
