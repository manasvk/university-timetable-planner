import csv
import datetime as dt
import json
import math
import threading
import queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, font
from scheduler import prepare, solve, validate, quality, DAYS, HOURS, num, span, teaching_time, faculty_key, faculty_names, display_hours, teaching_hours, offering_name
from editing import ScheduleEditor
from offerings import build_config
from exports import export_all, clock
from calendar_schedule import check_one_offs, date_for_day, identify_meetings, monday, week_schedule

BACKGROUND = '#edf2f4'
SURFACE = '#ffffff'
INK = '#152e37'
MUTED = '#4e656e'
LINE = '#d6e1e5'
ACCENT = '#00695d'


def parse_clock(text):
    hours, _, minutes = text.partition(':')
    return num(int(hours) + int(minutes or 0) / 60)


def split_faculty(text):
    return [name.strip() for name in text.replace(',', ';').split(';') if name.strip()]


class Editor(ttk.Frame):
    def __init__(self, parent, columns, widths, height=3, actions=(), sortable=False,
                 computed_columns=(), compute_values=None):
        super().__init__(parent, padding=(10, 5))
        self.columns = columns
        self.compute_values = compute_values
        self.row_order = []
        self.sort_column = None
        self.sort_descending = False
        self.search = tk.StringVar()
        self.count = tk.StringVar()
        layout = [*zip(columns, widths), *computed_columns]
        self.heading_labels = {column: column for column, _ in layout}
        self.tree = ttk.Treeview(self, columns=[column for column, _ in layout],
                                 show='headings', selectmode='browse', height=height)
        for c,w in layout:
            self.tree.heading(c,text=c); self.tree.column(c,width=w,minwidth=65)
            if sortable:
                self.tree.heading(c, command=lambda column=c: self.sort_by(column))
        scroll=ttk.Scrollbar(self,orient='vertical',command=self.tree.yview)
        horizontal=ttk.Scrollbar(self,orient='horizontal',command=self.tree.xview); horizontal.grid(row=3,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=scroll.set,xscrollcommand=horizontal.set)
        self.tree.grid(row=2,column=0,sticky='nsew'); scroll.grid(row=2,column=1,sticky='ns')
        bar=ttk.Frame(self); bar.grid(row=1,column=0,sticky='ew',pady=(0, 10))
        for name,cmd in [('Add',self.add),('Edit',self.edit),('Remove',self.remove), *actions]:
            ttk.Button(bar,text=name,command=cmd).pack(side='left',padx=(0,6))
        if sortable:
            search = ttk.Frame(self)
            search.grid(row=0, column=0, sticky='ew', pady=(0, 10))
            ttk.Label(search, text='Find courses', style='Muted.TLabel').pack(side='left', padx=(0, 8))
            field = ttk.Entry(search, textvariable=self.search, width=28)
            field.pack(side='left', fill='x', expand=True)
            ttk.Button(search, text='Clear', command=lambda: self.search.set('')).pack(side='left', padx=6)
            ttk.Label(search, textvariable=self.count, style='Muted.TLabel').pack(side='right')
            field.bind('<Escape>', lambda event: self.search.set(''))
            self.search.trace_add('write', lambda *_: self.apply_sort())
        self.tree.tag_configure('alternate', background='#f3f7f8')
        self.columnconfigure(0,weight=1); self.rowconfigure(2,weight=1)
        self.tree.bind('<Double-1>', self.edit_clicked_row)
        self.tree.bind('<Return>', lambda event: self.edit())

    def edit_clicked_row(self, event):
        row = self.tree.identify_row(event.y)
        if row:
            self.tree.selection_set(row)
            self.edit()
    def rows(self):
        return [self.tree.item(item, 'values')[:len(self.columns)] for item in self.row_order]

    def display_values(self, row):
        return (*row, *self.compute_values(row)) if self.compute_values else row

    def load(self, rows):
        self.tree.delete(*self.row_order)
        self.row_order = [self.tree.insert('', 'end', values=self.display_values(row)) for row in rows]
        if self.search.get():
            self.search.set('')
        else:
            self.apply_sort()

    def sort_by(self, column):
        if self.sort_column:
            self.tree.heading(self.sort_column, text=self.heading_labels[self.sort_column])
        self.sort_descending = column == self.sort_column and not self.sort_descending
        self.sort_column = column
        arrow = '▼' if self.sort_descending else '▲'
        self.tree.heading(column, text=f'{self.heading_labels[column]} {arrow}')
        self.apply_sort()
        self.tree.yview_moveto(0)

    def apply_sort(self):
        column = self.sort_column
        populated, empty = [], []
        terms = self.search.get().casefold().split()
        for item in self.row_order:
            if terms:
                row = self.tree.item(item, 'values')
                searchable = ' '.join(map(str, row)).casefold()
                if not all(term in searchable for term in terms):
                    self.tree.detach(item)
                    if item in self.tree.selection():
                        self.tree.selection_remove(item)
                    continue
            key = self.sort_key(column, str(self.tree.set(item, column)).strip()) if column else None
            if key is None:
                empty.append(item)
            else:
                populated.append((key, item))
        populated.sort(key=lambda entry: entry[0], reverse=self.sort_descending)
        visible = [item for _, item in populated] + empty
        for index, item in enumerate(visible):
            self.tree.move(item, '', index)
            self.tree.item(item, tags=('alternate',) if index % 2 else ())
        total = len(self.row_order)
        self.count.set(f'{len(visible)} of {total} courses' if terms else f'{total} courses')

    @staticmethod
    def sort_key(column, value):
        if not value:
            return None
        if column in ('Hours', 'Duration', 'Enrolment (optional)'):
            try:
                number = float(value)
            except ValueError:
                return None
            return number if math.isfinite(number) else None
        if column == 'Faculty (; separated)':
            return tuple(faculty_key(name) for name in split_faculty(value))
        if column == 'Semester':
            return tuple(map(int, value.split(', ')))
        return value.casefold()
    def dialog(self,values):
        win=tk.Toplevel(self); win.title('Edit entry'); win.transient(self.winfo_toplevel()); win.grab_set(); win.resizable(False,False)
        variables=[]; result=[]
        for i,(label,value) in enumerate(zip(self.columns,values)):
            ttk.Label(win,text=label).grid(row=i,column=0,sticky='w',padx=12,pady=6)
            v=tk.StringVar(value=value); variables.append(v)
            ent=ttk.Entry(win,textvariable=v,width=48); ent.grid(row=i,column=1,padx=12,pady=6)
            if i==0: ent.focus_set()
        def save():
            result.extend(v.get().strip() for v in variables); win.destroy()
        ttk.Button(win,text='Save',command=save).grid(row=len(variables),column=1,sticky='e',padx=12,pady=12)
        win.bind('<Return>',lambda e:save()); win.bind('<Escape>',lambda e:win.destroy()); self.wait_window(win)
        return result
    def add(self):
        row=self.dialog(['']*len(self.columns))
        if row:
            item = self.tree.insert('', 'end', values=self.display_values(row))
            self.row_order.append(item)
            if self.search.get():
                self.search.set('')
            else:
                self.apply_sort()
            self.tree.selection_set(item)
            self.tree.focus(item)
            self.tree.see(item)
    def edit(self):
        ids=self.tree.selection()
        if ids:
            row=self.dialog(self.tree.item(ids[0],'values')[:len(self.columns)])
            if row:
                self.tree.item(ids[0], values=self.display_values(row))
                self.apply_sort()
                if ids[0] in self.tree.get_children():
                    self.tree.see(ids[0])
    def remove(self):
        for item in self.tree.selection():
            self.tree.delete(item)
            self.row_order.remove(item)
        self.apply_sort()


class MoveDialog(tk.Toplevel):
    def __init__(self, app, index, target, exchange=None):
        super().__init__(app)
        self.app = app
        self.editor = app.editor
        self.week = app.active_week
        self.index = index
        self.target = target
        self.target_date = ''
        self.drop_position = target
        self.exchange = exchange
        self.origin = self.position(index)
        self.moves = {}
        self.pending = []
        self.panel = None
        self.title('Move class')
        self.transient(app)
        self.geometry('890x560')
        self.minsize(740, 490)
        self.bind('<Escape>', lambda event: self.destroy())
        self.show_target()
        self.grab_set()

    def position(self, index):
        a = self.editor.schedule[index]
        return a['day'], a['hour'], a['room']

    def description(self, index):
        a = self.editor.schedule[index]
        return f'{a["course"]} · {a["day"]} {clock(a["hour"])} · {a["room"]}'

    def screen(self, heading, index, destination, date=''):
        if self.panel is not None:
            self.panel.destroy()
        self.panel = ttk.Frame(self, padding=16)
        self.panel.pack(fill='both', expand=True)
        ttk.Label(self.panel, text=heading, font=(self.app.ui_font, 13, 'bold')).pack(anchor='w')
        ttk.Label(self.panel, text=self.description(index), wraplength=640).pack(anchor='w', pady=(4, 10))
        bar = ttk.Frame(self.panel)
        bar.pack(side='bottom', fill='x')
        ttk.Button(bar, text='Cancel', command=self.destroy).pack(side='right')
        fields = ttk.Frame(self.panel)
        fields.pack(fill='x')
        config = self.editor.config
        self.day = tk.StringVar(value=destination[0])
        self.date = tk.StringVar(value=date)
        self.date_error = None
        self.syncing_date = False
        self.hour = tk.StringVar(value=clock(destination[1]))
        self.room = tk.StringVar(value=destination[2])
        for col, (label, variable, values) in enumerate((
                ('Day', self.day, list(config['calendar_days']) if self.week else config.get('days', DAYS)),
                ('Date (YYYY-MM-DD, optional)', self.date, None),
                ('Start time', self.hour, [clock(hour) for hour in display_hours(config)]))):
            fields.columnconfigure(col, weight=1)
            ttk.Label(fields, text=label).grid(row=0, column=col, sticky='w', padx=4)
            widget = (ttk.Entry(fields, textvariable=variable, width=14) if values is None else
                      ttk.Combobox(fields, textvariable=variable, values=values, state='readonly', width=10))
            widget.grid(row=1, column=col, sticky='ew', padx=4)
        scope = f'Moves apply only to the week of {self.week.isoformat()}.' if self.week else 'Moves apply to every week.'
        ttk.Label(fields, text=scope, style='Muted.TLabel').grid(
            row=2, column=0, columnspan=3, sticky='w', padx=4, pady=(4, 0))
        body = ttk.Frame(self.panel)
        body.pack(fill='both', expand=True, pady=10)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)
        room_panel = ttk.Frame(body, padding=(0, 0, 12, 0))
        room_panel.grid(row=0, column=0, sticky='nsew')
        self.room_count = tk.StringVar()
        ttk.Label(room_panel, textvariable=self.room_count).pack(anchor='w', pady=(0, 4))
        self.room_list = ttk.Treeview(room_panel, columns=('room', 'seats', 'status'), height=8,
                                      show='headings', selectmode='browse')
        for column, label, width in (('room', 'Room', 112), ('seats', 'Seats', 54), ('status', 'Availability', 210)):
            self.room_list.heading(column, text=label)
            self.room_list.column(column, width=width, minwidth=48, stretch=column == 'status')
        self.room_list.tag_configure('available', foreground=ACCENT)
        self.room_list.tag_configure('unavailable', foreground=MUTED)
        room_scroll = ttk.Scrollbar(room_panel, orient='vertical', command=self.room_list.yview)
        self.room_list.configure(yscrollcommand=room_scroll.set)
        room_scroll.pack(side='right', fill='y')
        self.room_list.pack(side='left', fill='both', expand=True)
        self.room_rows = None
        self.side = ttk.Frame(body)
        self.side.grid(row=0, column=1, sticky='nsew')
        ttk.Label(self.side, text='Placement details').pack(anchor='w', pady=(0, 4))
        feedback = ttk.Frame(self.side)
        feedback.pack(fill='x', pady=(0, 8))
        self.details = tk.Text(feedback, height=5, width=32, wrap='word', state='disabled', relief='flat',
                               padx=8, pady=6, font=(self.app.ui_font, 10))
        scrollbar = ttk.Scrollbar(feedback, orient='vertical', command=self.details.yview)
        scrollbar.pack(side='right', fill='y')
        self.details.configure(yscrollcommand=scrollbar.set)
        self.details.pack(side='left', fill='x', expand=True)
        return bar

    def selected_position(self):
        return self.day.get(), parse_clock(self.hour.get()), self.room.get()

    def feedback(self, reasons):
        self.details.configure(state='normal')
        self.details.delete('1.0', 'end')
        self.details.insert('1.0', '\n'.join(reasons) if reasons else 'This placement is available.')
        self.details.configure(state='disabled')

    def watch_position(self, update):
        def from_date(*_):
            value = self.date.get().strip()
            self.date_error = None
            if value:
                try:
                    parsed = dt.date.fromisoformat(value)
                    if parsed.isoformat() != value:
                        raise ValueError
                except ValueError:
                    self.date_error = 'Enter the date as YYYY-MM-DD.'
                else:
                    weekday = (*DAYS, 'Saturday', 'Sunday')[parsed.weekday()]
                    if self.week:
                        matching = next((day for day, stamp in self.editor.config['calendar_days'].items()
                                         if stamp == value), None)
                    else:
                        matching = next((day for day in self.editor.config.get('days', DAYS)
                                         if day.casefold() in (weekday.casefold(), weekday[:3].casefold())), None)
                    if matching is None:
                        self.date_error = ('Choose a teaching date inside the selected week.' if self.week else
                                           f'{weekday} is outside the configured timetable days.')
                    elif matching != self.day.get():
                        self.syncing_date = True
                        self.day.set(matching)
                        self.syncing_date = False
                        return
            update()

        def from_day(*_):
            if self.date.get() and not self.syncing_date:
                self.date.set('')
            else:
                update()

        def from_room_list(_):
            selected = self.room_list.selection()
            if selected and selected[0] != self.room.get():
                self.room.set(selected[0])

        for variable in (self.hour, self.room):
            variable.trace_add('write', update)
        self.day.trace_add('write', from_day)
        self.date.trace_add('write', from_date)
        self.room_list.bind('<<TreeviewSelect>>', from_room_list)
        from_date()

    def show_rooms(self, rooms):
        rows = sorted(rooms.items(), key=lambda item: bool(item[1]))
        if rows != self.room_rows:
            self.room_rows = rows
            self.room_list.delete(*self.room_list.get_children())
            for room, reasons in rows:
                self.room_list.insert('', 'end', iid=room, values=(
                    room, self.editor.config['rooms'][room], reasons[0] if reasons else 'Available'
                ), tags=('unavailable' if reasons else 'available',))
        room = self.room.get()
        if room in rooms and self.room_list.selection() != (room,):
            self.room_list.selection_set(room)
        self.room_count.set(f'{sum(not reasons for reasons in rooms.values())} of {len(rooms)} rooms available'
                            if rooms else 'Room availability')

    def placement_availability(self, editor, index, ignore=None):
        if self.date_error:
            self.show_rooms({})
            return [self.date_error]
        day, hour, room = self.selected_position()
        if self.week and day not in editor.config['calendar_days']:
            self.show_rooms({})
            return ['Choose a day inside the selected week.']
        name = self.editor.schedule[index]['course']
        conflicts, rooms = editor.availability(name, day, hour, ignore, detailed=True)
        self.show_rooms({name: reasons or (['Class placement blocked'] if conflicts else [])
                         for name, reasons in rooms.items()})
        return conflicts + rooms[room]

    def show_target(self):
        bar = self.screen('Choose a destination', self.index, self.target, self.target_date)
        ttk.Label(self.side, text='Classes at the destination').pack(anchor='w')
        conflicts = tk.Listbox(self.side, height=4, width=28, exportselection=False, relief='flat',
                               font=(self.app.ui_font, 10))
        conflicts.pack(fill='both', expand=True, pady=(4, 8))
        blockers = []
        candidates = []

        def update(*_):
            day, hour, room = self.selected_position()
            reasons = self.placement_availability(self.editor, self.index, self.index)
            blockers[:] = [] if self.date_error else self.editor.move_blockers(self.index, day, hour, room)
            candidates[:] = blockers
            if not self.date_error and (day, hour, room) == self.drop_position and self.exchange is not None and self.exchange not in candidates:
                candidates.append(self.exchange)
            self.feedback(reasons)
            conflicts.delete(0, 'end')
            for index in candidates:
                conflicts.insert('end', self.description(index))
            if candidates:
                conflicts.selection_set(candidates.index(self.exchange) if self.exchange in candidates else 0)
            direct.state(['disabled' if reasons or (day, hour, room) == self.origin else '!disabled'])
            swap.state(['!disabled' if candidates else 'disabled'])
            course = self.editor.courses[self.editor.schedule[self.index]['course']]
            can_relocate = (blockers and (day, hour) in course['starts'] and room in course['rooms']
                            and (not self.week or day in self.editor.config['calendar_days']))
            relocate.state(['!disabled' if can_relocate else 'disabled'])

        def swap_positions():
            selected = conflicts.curselection()
            if selected:
                other = candidates[selected[0]]
                self.commit({self.index: self.position(other), other: self.origin})

        def start_relocation():
            self.target = self.selected_position()
            self.target_date = self.date.get().strip()
            self.moves = {self.index: self.target}
            self.pending = list(blockers)
            try:
                self.editor.preview_moves(self.moves, self.pending)
            except ValueError as error:
                self.feedback([str(error)])
                return
            self.show_relocation(0)

        direct = ttk.Button(bar, text='Move here', style='Accent.TButton',
                            command=lambda: self.commit({self.index: self.selected_position()}))
        direct.pack(side='left')
        swap = ttk.Button(bar, text='Swap with selected', command=swap_positions)
        swap.pack(side='left', padx=6)
        relocate = ttk.Button(bar, text='Move here and reschedule…', command=start_relocation)
        relocate.pack(side='left')
        self.watch_position(update)

    def show_relocation(self, step):
        index = self.pending[step]
        draft = self.editor.preview_moves(self.moves, self.pending[step:])
        name = self.editor.schedule[index]['course']
        free = self.suggested_position(draft, name) or self.position(index)
        bar = self.screen(f'Reschedule displaced class {step + 1} of {len(self.pending)}', index, free)
        ttk.Label(self.side, text=f'The first class is staged at {self.target[0]} {clock(self.target[1])} '
                                  f'in {self.target[2]}. All moves are saved together.',
                  wraplength=260).pack(anchor='w')

        def update(*_):
            reasons = self.placement_availability(draft, index)
            self.feedback(reasons)
            forward.state(['disabled' if reasons else '!disabled'])

        def advance():
            moves = {**self.moves, index: self.selected_position()}
            if step + 1 == len(self.pending):
                self.commit(moves)
            else:
                self.moves = moves
                self.show_relocation(step + 1)

        def back():
            if step == 0:
                self.show_target()
            else:
                del self.moves[self.pending[step - 1]]
                self.show_relocation(step - 1)

        forward = ttk.Button(bar, text='Apply all moves' if step + 1 == len(self.pending) else 'Next class',
                             style='Accent.TButton', command=advance)
        forward.pack(side='left')
        ttk.Button(bar, text='Back', command=back).pack(side='left', padx=8)
        self.watch_position(update)

    def suggested_position(self, draft, name):
        day, hour, preferred = self.origin
        for d, h in dict.fromkeys([(day, hour), *draft.courses[name]['starts']]):
            if self.week and d not in draft.config['calendar_days']:
                continue
            conflicts, rooms = draft.availability(name, d, h)
            if not conflicts:
                available = [room for room, reasons in rooms.items() if not reasons]
                if available:
                    return d, h, preferred if preferred in available else available[0]
        return None

    def commit(self, moves):
        try:
            if self.week:
                self.app.edit_week_meetings(moves)
            else:
                self.app.edit_recurring(self.editor.rearrange, moves)
                self.app.show_week()
        except ValueError as error:
            self.feedback([str(error)])
            return
        self.destroy()
        description = 'Class moved' if len(moves) == 1 else f'{len(moves)} classes moved together'
        self.app.status.set(description + (' for this week only.' if self.week else ' for all weeks.'))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('University Timetable Planner')
        self.geometry('1200x800')
        self.minsize(850, 650)
        self.configure(bg=BACKGROUND)
        self.result = self.generated_config = self.editor = None
        self.recurring = None
        self.semester = (None, None)
        self.one_offs = []
        self.week_changes = {}
        self.cleared_weeks = set()
        self.week_history = {}
        self.active_week = None
        self.week_labels = {}
        self.events = queue.Queue()
        self.busy = False
        families = set(font.families(self))
        self.ui_font = next((family for family in ('Segoe UI', 'DejaVu Sans', 'Arial') if family in families),
                            font.nametofont('TkDefaultFont', root=self).actual('family'))
        self.configure_styles()
        self.card_font = font.Font(root=self, family=self.ui_font, size=10, weight='bold')

        header = ttk.Frame(self, style='Surface.TFrame', padding=(22, 16))
        header.pack(fill='x')
        ttk.Label(header, text='University Timetable Planner', style='Title.TLabel').pack(side='left')
        self.generate_button = ttk.Button(header, text='Generate timetable', style='Accent.TButton',
                                          command=self.generate)
        self.generate_button.pack(side='right')
        ttk.Button(header, text='Import course offerings', command=self.import_offerings).pack(side='right', padx=8)
        self.menu_button(header, 'File', [
            ('Open configuration…', self.load_file), ('Save configuration…', self.save_file),
            ('Load default offerings', self.load_default_offerings), ('Load example', self.load_example), None,
            ('Open timetable…', self.open_schedule), ('Save timetable…', self.save_schedule),
        ]).pack(side='right')

        self.status = tk.StringVar(value='Ready')
        ttk.Label(self, textvariable=self.status, padding=(22, 8), style='Status.TLabel').pack(side='bottom', fill='x')
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill='both', expand=True, padx=16, pady=(12, 0))
        setup = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(setup, text='Configure')
        config_tabs = ttk.Notebook(setup)
        config_tabs.pack(fill='both', expand=True)
        courses_page = ttk.Frame(config_tabs, padding=8)
        inventory_page = ttk.Frame(config_tabs, padding=8)
        config_tabs.add(courses_page, text='Courses')
        config_tabs.add(inventory_page, text='Cohorts, rooms & hours')
        config_tabs.enable_traversal()

        self.courses = Editor(courses_page, [
            'Course', 'Branches (comma-separated)', 'Faculty (; separated)', 'Hours', 'Enrolment (optional)',
            'Student IDs (optional)', 'Duration', 'Room type', 'Groups (JSON)', 'Allowed rooms',
            'Elective cohorts', 'Elective groups (JSON)',
        ], [285, 170, 155, 65, 80, 100, 75, 85, 130, 130, 145, 195], height=8,
            actions=[('Split into 2 × 90 min', self.split_course), ('Elective groups…', self.edit_elective_groups)],
            sortable=True,
            computed_columns=[('Semester', 90), ('Programme', 230)],
            compute_values=self.course_cohorts)
        self.courses.tree.configure(displaycolumns=('Course', 'Semester', 'Programme', 'Faculty (; separated)',
                                                    'Hours', 'Duration', 'Branches (comma-separated)',
                                                    *[column for column in self.courses.columns[1:]
                                                      if column not in ('Faculty (; separated)', 'Hours', 'Duration',
                                                                        'Branches (comma-separated)')]))
        for column, heading in (('Faculty (; separated)', 'Faculty'), ('Branches (comma-separated)', 'Cohorts'),
                                ('Enrolment (optional)', 'Enrolment')):
            self.courses.heading_labels[column] = heading
            self.courses.tree.heading(column, text=heading)
        self.courses.pack(fill='both', expand=True)

        settings = ttk.Frame(inventory_page)
        settings.pack(fill='x', pady=(0, 8))
        self.days = tk.StringVar()
        self.hours = tk.StringVar()
        self.seconds = tk.StringVar(value='30')
        for col, (label, var) in enumerate([
            ('Days', self.days), ('Start hours', self.hours), ('Search seconds', self.seconds),
        ]):
            settings.columnconfigure(col, weight=1)
            ttk.Label(settings, text=label).grid(row=0, column=col, sticky='w', padx=6)
            ttk.Entry(settings, textvariable=var, width=10).grid(row=1, column=col, sticky='ew', padx=6)
        ttk.Label(settings, text='Classes end by 20:00. Lunch 12–14 and Friday from noon are blocked.').grid(
            row=2, column=0, columnspan=3, sticky='w', padx=6, pady=(4, 0)
        )
        pair = ttk.Frame(inventory_page)
        pair.pack(fill='both', expand=True)
        pair.columnconfigure((0, 1), weight=1, uniform='inventory')
        pair.rowconfigure(1, weight=1)
        ttk.Label(pair, text='Branches and student counts').grid(row=0, column=0, sticky='w', padx=10)
        ttk.Label(pair, text='Classrooms and capacities').grid(row=0, column=1, sticky='w', padx=10)
        self.branches = Editor(pair, ['Branch', 'Students', 'Groups (JSON)'], [150, 75, 160])
        self.rooms = Editor(pair, ['Room', 'Seats', 'Type'], [190, 85, 90])
        self.branches.grid(row=1, column=0, sticky='nsew')
        self.rooms.grid(row=1, column=1, sticky='nsew')
        self.output = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(self.output, text='Timetable')
        top = ttk.Frame(self.output)
        top.pack(fill='x', pady=(0, 8))
        ttk.Label(top, text='View by', style='Muted.TLabel').pack(side='left', padx=(0, 8))
        self.mode = tk.StringVar(value='Branch')
        self.choice = tk.StringVar()
        self.modebox = ttk.Combobox(top, textvariable=self.mode, values=['Branch','Group','Faculty','Classroom','Master'],
                                    state='readonly', width=12)
        self.modebox.pack(side='left')
        self.modebox.bind('<<ComboboxSelected>>', lambda event: self.update_choices())
        self.choose = ttk.Combobox(top, textvariable=self.choice, state='readonly', width=22)
        self.choose.pack(side='left', padx=8)
        self.choose.bind('<<ComboboxSelected>>', lambda event: self.render())
        self.menu_button(top, 'Export', [('Current view as CSV…', self.export),
                                         ('Excel workbooks and faculty CSVs…', self.export_everything)]).pack(side='right')
        self.week_choice = tk.StringVar(value='Choose a week')
        self.week_picker = ttk.Combobox(top, textvariable=self.week_choice, values=list(self.week_labels),
                                        state='disabled', width=23)
        self.week_picker.pack(side='left', padx=(0, 6))
        self.week_picker.bind('<<ComboboxSelected>>', lambda event: self.select_week())
        ttk.Button(top, text='Semester weeks…', command=self.set_semester).pack(side='left')
        editbar = ttk.Frame(self.output)
        editbar.pack(fill='x', pady=(0, 8))
        self.edit_scope = tk.StringVar(value='week')
        for label, scope in [('All weeks', 'all'), ('Selected week', 'week')]:
            ttk.Radiobutton(editbar, text=label, value=scope, variable=self.edit_scope,
                            command=self.select_edit_scope).pack(side='left', padx=(0, 10))
        for label, command in [('Place a class', self.manual), ('New course', lambda: self.manual(new_course=True)),
                               ('Undo', self.undo)]:
            button = ttk.Button(editbar, text=label, command=command)
            button.pack(side='left', padx=(0, 6))
            if label == 'New course':
                self.new_course_button = button
        self.menu_button(editbar, 'Timetable file', [('Open timetable…', self.open_schedule),
                                                    ('Save timetable…', self.save_schedule),
                                                    ('Edit recurring classes', self.edit_recurring_view),
                                                    ('Clear selected week…', self.clear_week),
                                                    ('Start blank timetable', self.blank)]).pack(side='right')
        self.summary = tk.StringVar()
        ttk.Label(self.output, textvariable=self.summary, style='Muted.TLabel').pack(anchor='w', pady=(0, 7))
        holder=ttk.Frame(self.output); holder.pack(fill='both',expand=True); self.canvas=tk.Canvas(holder,bg='white',highlightthickness=0); sy=ttk.Scrollbar(holder,orient='vertical',command=self.canvas.yview); sx=ttk.Scrollbar(holder,orient='horizontal',command=self.canvas.xview); self.canvas.configure(yscrollcommand=sy.set,xscrollcommand=sx.set); self.canvas.grid(row=0,column=0,sticky='nsew'); sy.grid(row=0,column=1,sticky='ns'); sx.grid(row=1,column=0,sticky='ew'); holder.rowconfigure(0,weight=1); holder.columnconfigure(0,weight=1); self.canvas.bind('<Configure>',lambda e:self.render())
        self.drag = None
        self.drag_scroll = None
        self.grid_bounds = {}
        self.cards = {}
        self.canvas.bind('<ButtonPress-1>', self.press_grid)
        self.canvas.bind('<B1-Motion>', self.drag_grid)
        self.canvas.bind('<ButtonRelease-1>', self.release_grid)
        self.canvas.bind('<Escape>', self.cancel_drag)
        self.stats=ttk.Frame(self.tabs,padding=15); self.tabs.add(self.stats,text='Statistics'); self.stats_text=tk.Text(self.stats,font='TkFixedFont',bg=SURFACE,fg=INK,relief='flat',padx=18,pady=18,state='disabled'); self.stats_text.pack(fill='both',expand=True)
        self.load_default_offerings()
        self.after(100, self.poll)

    def configure_styles(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        normal = (self.ui_font, 10)
        style.configure('TFrame', background=BACKGROUND)
        style.configure('Surface.TFrame', background=SURFACE)
        style.configure('TLabel', background=BACKGROUND, foreground=INK, font=normal)
        style.configure('Title.TLabel', background=SURFACE, foreground=INK, font=(self.ui_font, 18, 'bold'))
        style.configure('Muted.TLabel', foreground=MUTED)
        style.configure('Status.TLabel', background='#e1ebed', foreground=INK)
        for name in ('TButton', 'TMenubutton'):
            style.configure(name, background=SURFACE, bordercolor=LINE, lightcolor=SURFACE,
                            darkcolor=LINE, foreground=INK, font=normal, padding=(9, 5))
            style.map(name, background=[('active', '#daece9')])
        style.configure('Accent.TButton', background=ACCENT, bordercolor=ACCENT, foreground='white',
                        lightcolor=ACCENT, darkcolor=ACCENT, font=(self.ui_font, 10, 'bold'))
        style.map('Accent.TButton', background=[('disabled', '#657b80'), ('active', '#00574d')])
        style.configure('TNotebook', background=BACKGROUND, bordercolor=LINE)
        style.configure('TNotebook.Tab', background='#e0eaed', foreground=MUTED, padding=(16, 8), font=normal)
        style.map('TNotebook.Tab', background=[('selected', SURFACE)], foreground=[('selected', INK)])
        line_height = font.Font(root=self, font=normal).metrics('linespace')
        style.configure('Treeview', background=SURFACE, fieldbackground=SURFACE, foreground=INK,
                        bordercolor=LINE, rowheight=max(29, line_height + 10), font=normal)
        style.configure('Treeview.Heading', background='#e0eaed', foreground=INK,
                        bordercolor=LINE, padding=(5, 6), font=(self.ui_font, 10, 'bold'))
        style.map('Treeview', background=[('selected', '#cee8e3')], foreground=[('selected', '#114840')])
        style.configure('TEntry', padding=4, bordercolor=LINE)
        style.configure('TCombobox', padding=4, bordercolor=LINE, arrowsize=12)
        style.map('TCombobox', fieldbackground=[('readonly', SURFACE)], foreground=[('readonly', INK)])

    @staticmethod
    def menu_button(parent, text, commands):
        button = ttk.Menubutton(parent, text=text)
        menu = tk.Menu(button, tearoff=False)
        for item in commands:
            if item is None:
                menu.add_separator()
            else:
                label, command = item
                menu.add_command(label=label, command=command)
        button.configure(menu=menu)
        return button
    def load_config(self,c):
        prepare(c)
        self.base_config = c
        self.branches.load([(b, n, json.dumps(c.get('groups', {}).get(b, {}))) for b, n in c['branches'].items()])
        self.rooms.load([(r, n, c.get('room_types', {}).get(r, 'classroom')) for r, n in c['rooms'].items()])
        self.courses.load([
            (x['name'], ', '.join(x['branches']), '; '.join(x.get('faculty', [])), x['hours'],
             x.get('students', ''), ', '.join(map(str, x.get('student_ids', []))),
             x.get('duration', 1), x.get('room_type', 'classroom'), json.dumps(x.get('groups', {})),
             ', '.join(x.get('allowed_rooms', [])), ', '.join(x.get('elective_cohorts', [])),
             json.dumps(x['elective_groups']) if x.get('elective_groups') else '')
            for x in c['courses']
        ])
        self.days.set(', '.join(c.get('days', DAYS)))
        self.hours.set(', '.join(map(str, teaching_hours(c))))
        self.status.set('Configuration loaded. Generate to update results.')
    def load_example(self):
        self.load_config(json.loads(Path(__file__).with_name('example.json').read_text()))

    def load_default_offerings(self):
        if self.busy:
            return
        base = json.loads(Path(__file__).with_name('btech_university.json').read_text(encoding='utf-8'))
        workbook = Path(__file__).with_name('btech_years_2_3_offerings.xlsx')
        try:
            config, _ = build_config(workbook, base)
            self.load_config(config)
        except (OSError, ValueError) as error:
            self.load_config(base)
            self.status.set(f'Default workbook could not load. Older B.Tech. configuration loaded. {error}')
            return
        self.status.set('Year 2 and Year 3 offerings loaded. Generate to create the timetable.')

    def course_cohorts(self, row):
        metadata = self.base_config.get('cohort_metadata', {})
        cohorts = [cohort.strip() for cohort in row[1].split(',') if cohort.strip()]
        semesters = sorted({metadata[cohort]['semester'] for cohort in cohorts if cohort in metadata})
        programmes = {metadata.get(cohort, {}).get('programme') or cohort for cohort in cohorts}
        return ', '.join(map(str, semesters)), '; '.join(sorted(programmes, key=str.casefold))

    def split_course(self):
        tree = self.courses.tree
        selection = tree.selection()
        try:
            hours = num(tree.set(selection[0], 'Hours')) if selection else 0
        except ValueError:
            hours = 0
        if hours != 3:
            self.status.set('Select a course with 3 weekly hours to split it into two meetings.')
            return
        item = selection[0]
        tree.set(item, 'Duration', '1.5')
        self.courses.apply_sort()
        if item in tree.get_children():
            tree.see(item)
        self.status.set(f'{tree.set(item, "Course")} now has two 90-minute blocks. Generate to apply.')

    def edit_elective_groups(self):
        tree = self.courses.tree
        selection = tree.selection()
        if not selection:
            self.status.set('Select a course to set its elective groups.')
            return
        offering = offering_name(tree.set(selection[0], 'Course'))
        column = 'Elective groups (JSON)'
        required, ungrouped = '(Required)', '(Ungrouped elective)'
        choices, current, related = {}, {}, []
        try:
            for item in self.courses.row_order:
                groups = json.loads(tree.set(item, column) or '{}')
                if not isinstance(groups, dict):
                    raise ValueError('Elective groups must map cohorts to group names.')
                for cohort, group in groups.items():
                    choices.setdefault(cohort, set()).add(group)
                if offering_name(tree.set(item, 'Course')) != offering:
                    continue
                cohorts = [b.strip() for b in tree.set(item, 'Branches (comma-separated)').split(',') if b.strip()]
                legacy = {b.strip() for b in tree.set(item, 'Elective cohorts').split(',')}
                related.append((item, cohorts))
                for cohort in cohorts:
                    value = groups.get(cohort, ungrouped if cohort in legacy else required)
                    previous = current.get(cohort, required)
                    if value != required or previous == required:
                        current[cohort] = value
        except (ValueError, TypeError) as error:
            messagebox.showerror('Elective groups', str(error), parent=self)
            return

        dialog = tk.Toplevel(self)
        dialog.title('Elective groups')
        dialog.transient(self)
        dialog.grab_set()
        form = ttk.Frame(dialog, padding=14)
        form.pack(fill='both', expand=True)
        ttk.Label(form, text=offering, wraplength=480).pack(anchor='w')
        ttk.Label(form, text='Pick or type a group name for each cohort. Courses in the same group are alternatives.',
                  wraplength=480).pack(anchor='w', pady=(4, 10))
        fields = {}
        for cohort, value in sorted(current.items()):
            row = ttk.Frame(form)
            row.pack(fill='x', pady=3)
            ttk.Label(row, text=cohort, width=20).pack(side='left')
            field = tk.StringVar(value=value)
            fields[cohort] = field
            ttk.Combobox(row, textvariable=field, values=(required, ungrouped, *sorted(choices.get(cohort, ()))),
                         width=33).pack(side='left', fill='x', expand=True)

        def save():
            values = {cohort: field.get().strip() for cohort, field in fields.items()}
            for item, cohorts in related:
                groups = {b: values[b] for b in cohorts if values[b] not in ('', required, ungrouped)}
                tree.set(item, column, json.dumps(groups) if groups else '')
                tree.set(item, 'Elective cohorts', ', '.join(b for b in cohorts if values[b] == ungrouped))
            self.courses.apply_sort()
            self.status.set('Elective groups updated. Generate to apply them to the timetable.')
            dialog.destroy()

        ttk.Button(form, text='Save', command=save).pack(anchor='e', pady=(10, 0))
        dialog.bind('<Escape>', lambda event: dialog.destroy())

    def config(self):
        def split(s): return [x.strip() for x in s.split(',') if x.strip()]
        def mapping(rows):
            out={}
            for name,n,*_ in rows:
                if name in out: raise ValueError('Duplicate name: '+name)
                out[name]=int(n)
            return out
        c=dict(branches=mapping(self.branches.rows()),rooms=mapping(self.rooms.rows()),days=split(self.days.get()),hours=sorted(map(int,split(self.hours.get()))),courses=[])
        c['groups']={b:json.loads(g) for b,n,g in self.branches.rows() if g and json.loads(g)}
        c['room_types']={r:t or 'classroom' for r,n,t in self.rooms.rows()}
        if 'source_metadata' in self.base_config: c['source_metadata']=self.base_config['source_metadata']
        if 'room_names' in self.base_config: c['room_names']=self.base_config['room_names']
        if 'branch_names' in self.base_config: c['branch_names']={b:n for b,n in self.base_config['branch_names'].items() if b in c['branches']}
        if 'cohort_metadata' in self.base_config:
            c['cohort_metadata'] = {b: info for b, info in self.base_config['cohort_metadata'].items()
                                    if b in c['branches']}
        for name,bs,teachers,h,n,ids,dur,kind,groups,allowed,electives,choices in self.courses.rows():
            row=dict(name=name,branches=split(bs),hours=num(h),duration=num(dur or 1),room_type=kind or 'classroom')
            if split_faculty(str(teachers)): row['faculty']=split_faculty(str(teachers))
            if groups: row['groups']=json.loads(groups)
            if allowed: row['allowed_rooms']=split(allowed)
            if n: row['students']=int(n)
            if ids: row['student_ids']=split(ids)
            if electives: row['elective_cohorts']=split(electives)
            if choices: row['elective_groups']=json.loads(choices)
            c['courses'].append(row)
        prepare(c); return c
    def import_offerings(self):
        if self.busy: return
        p=filedialog.askopenfilename(title='Course offerings sheet',filetypes=[('Excel or CSV','*.xlsx *.xlsm *.csv')])
        if not p: return
        try:
            base=dict(rooms={r:int(n) for r,n,t in self.rooms.rows()},room_types={r:t or 'classroom' for r,n,t in self.rooms.rows()},
                      days=[d.strip() for d in self.days.get().split(',') if d.strip()],hours=sorted(int(h) for h in self.hours.get().split(',') if h.strip()))
            if 'room_names' in self.base_config: base['room_names']=self.base_config['room_names']
            config,notes=build_config(p,base)
            self.load_config(config)
        except Exception as e: messagebox.showerror('Cannot import offerings',str(e)); return
        self.status.set('Offerings imported. Check the course list, then Generate.')
        notes.append(f"{len(config['courses'])} session series for {len(config['branches'])} cohorts. Rooms, days and hours were kept.")
        messagebox.showinfo('Offerings imported','\n\n'.join(notes))
    def load_file(self):
        p=filedialog.askopenfilename(filetypes=[('JSON','*.json')]);
        if p:
            try: self.load_config(json.loads(Path(p).read_text()))
            except Exception as e: messagebox.showerror('Invalid configuration',str(e))
    def save_file(self):
        try: c=self.config()
        except Exception as e: messagebox.showerror('Invalid configuration',str(e)); return
        p=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('JSON','*.json')]);
        if p: Path(p).write_text(json.dumps(c,indent=2))
    def generate(self):
        if self.busy: return
        try:
            c=self.config(); seconds=int(self.seconds.get());
            if not 1<=seconds<=300: raise ValueError('Search seconds must be 1–300.')
        except Exception as e: messagebox.showerror('Invalid configuration',str(e)); return
        if self.semester[0] is None:
            self.set_semester(lambda: self.generate_schedule(c, seconds))
        else:
            self.generate_schedule(c, seconds)

    def generate_schedule(self, c, seconds):
        self.busy=True; self.generate_button.configure(state='disabled'); self.status.set('Searching for a timetable…')
        def work():
            try: self.events.put((c,solve(c,seconds=seconds),None))
            except Exception as e: self.events.put((c,None,str(e)))
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        try:
            c,r,error=self.events.get_nowait(); self.busy=False; self.generate_button.configure(state='normal')
            if error: self.status.set(error); messagebox.showerror('Scheduling error',error)
            elif r['status']!='valid':
                msg='No feasible timetable exists.' if r['status']=='infeasible' else 'Search limit reached; infeasibility is not proven.'; self.status.set(msg); messagebox.showwarning('Scheduling result',msg)
            else:
                errors=validate(c,r['schedule'])
                if errors: messagebox.showerror('Validation failed','\n'.join(errors)); self.status.set('Validation failed')
                else:
                    try:
                        self.install_editor(c, r['schedule'])
                    except ValueError as error:
                        self.status.set('Generated timetable conflicts with a one-off.')
                        messagebox.showerror('Cannot replace timetable', str(error))
                    else:
                        self.status.set('Generated successfully — all hard constraints passed.')
        except queue.Empty: pass
        self.after(100,self.poll)

    def set_semester(self, after_save=None):
        if self.busy:
            return

        def save(start, end):
            if self.recurring:
                check_one_offs(self.recurring.config, self.recurring.schedule, self.one_offs, (start, end),
                               cleared_weeks=self.cleared_weeks, week_changes=self.week_changes)
            self.semester = (start, end)
            self.update_weeks()
            if after_save is not None:
                after_save()

        self.date_dialog('Semester weeks', 'Enter the first day of the start week and the last day of the end week (YYYY-MM-DD).',
                         self.semester, 'Generate timetable' if after_save else 'Save weeks', save, required=True,
                         labels=('Start week date', 'End week date'))

    def update_weeks(self):
        start, end = self.semester
        self.week_labels = {}
        if start:
            week = monday(start)
            for number in range(1, (monday(end) - week).days // 7 + 2):
                self.week_labels[f'Week {number} · {week.isoformat()}'] = week
                week += dt.timedelta(days=7)
        self.week_picker.configure(values=list(self.week_labels))
        if self.week_choice.get() not in self.week_labels:
            self.week_choice.set(next(iter(self.week_labels), 'Choose a week'))
        self.select_week()

    def select_edit_scope(self):
        if self.edit_scope.get() == 'week' and not self.week_labels:
            self.edit_scope.set('all')
            self.status.set('Set semester weeks before editing a selected week.')
            return
        self.select_week()

    def select_week(self):
        previous = self.active_week
        dated = self.edit_scope.get() == 'week' and bool(self.week_labels)
        self.week_picker.configure(state='readonly' if dated else 'disabled')
        self.active_week = self.week_labels.get(self.week_choice.get()) if dated else None
        if self.recurring:
            try:
                self.show_week()
            except ValueError as error:
                self.active_week = previous if previous in self.week_labels.values() else None
                self.week_choice.set(next((label for label, week in self.week_labels.items()
                                           if week == self.active_week), self.week_choice.get()))
                self.show_week()
                messagebox.showerror('Cannot display week', str(error))
        self.new_course_button.configure(text='Add one-off class' if self.active_week else 'New course')

    def edit_recurring_view(self):
        if not self.recurring or self.busy:
            return
        self.edit_scope.set('all')
        self.select_week()
        self.status.set('Editing recurring classes. Changes apply to every week.')

    def show_week(self):
        recurring = self.recurring
        self.editor = (ScheduleEditor(*week_schedule(recurring.config, recurring.schedule, self.active_week,
                                                    self.one_offs, self.semester, cleared_weeks=self.cleared_weeks,
                                                    week_changes=self.week_changes))
                       if self.active_week else recurring)
        self.result = {'schedule': self.editor.schedule}
        self.refresh_edit()

    def edit_recurring(self, action, *args):
        action(*args)
        try:
            if self.recurring:
                self.recurring.schedule = identify_meetings(self.recurring.schedule)
                check_one_offs(self.recurring.config, self.recurring.schedule, self.one_offs, self.semester,
                               cleared_weeks=self.cleared_weeks, week_changes=self.week_changes)
        except ValueError:
            self.recurring.undo()
            self.generated_config = self.editor.config
            self.result['schedule'] = self.editor.schedule
            raise

    def split_week_events(self):
        selected, other = [], []
        for event in self.one_offs:
            same_week = monday(dt.date.fromisoformat(event['date'])) == self.active_week
            (selected if same_week else other).append(event)
        return selected, other

    def change_week(self, events, cleared_weeks, edits=None):
        stamp = self.active_week.isoformat()
        changes = self.week_changes.copy()
        original_edits = changes.get(stamp, {})
        if edits is not None:
            if edits:
                changes[stamp] = edits
            else:
                changes.pop(stamp, None)
        check_one_offs(self.recurring.config, self.recurring.schedule, events, self.semester,
                       cleared_weeks=cleared_weeks, week_changes=changes)
        before, _ = self.split_week_events()
        was_cleared = self.active_week in self.cleared_weeks
        self.week_history.setdefault(self.active_week, []).append((before, was_cleared, original_edits))
        self.one_offs = events
        self.cleared_weeks = cleared_weeks
        self.week_changes = changes
        self.show_week()

    def clear_week(self):
        if self.busy:
            return
        if not self.recurring or self.active_week is None:
            self.status.set('Select a dated week to clear it.')
            return
        current, other = self.split_week_events()
        if self.active_week in self.cleared_weeks and not current:
            self.status.set('This week is already empty.')
            return
        if messagebox.askyesno('Clear selected week', f'Clear all classes in {self.week_choice.get()}? '
                               'You can use Undo to restore this week.', parent=self):
            self.change_week(other, self.cleared_weeks | {self.active_week}, {})
            self.status.set(f'{self.week_choice.get()} cleared.')

    def add_one_off(self, course, day, hour, room):
        stamp = date_for_day(self.active_week, day).isoformat()
        event = dict(date=stamp, course=course, hour=hour, room=room)
        self.change_week([*self.one_offs, event], self.cleared_weeks)

    def edit_week_meetings(self, moves):
        """Apply moves or cancellations to the selected week in one undo step."""
        edits = self.week_changes.get(self.active_week.isoformat(), {}).copy()
        events = list(self.one_offs)
        changed_one_offs = []
        for index, destination in moves.items():
            assignment = self.editor.schedule[index]
            if assignment.get('one_off'):
                event = next(event for event in self.one_offs if
                             (event['date'], event['course']['name']) == (assignment['date'], assignment['course']))
                events.remove(event)
                if destination is not None:
                    day, hour, room = destination
                    changed_one_offs.append(dict(event, date=date_for_day(self.active_week, day).isoformat(),
                                                 hour=hour, room=room))
            else:
                change = dict(zip(('day', 'hour', 'room'), destination)) if destination is not None else None
                edits[assignment['meeting_id']] = change
        self.change_week(events + changed_one_offs, self.cleared_weeks, edits)
    def update_choices(self):
        if not self.generated_config: return
        c=self.generated_config; mode=self.mode.get()
        cohorts = sorted(c['branches'], key=lambda b: (c.get('cohort_metadata', {}).get(b, {}).get('semester', 0), b)) if 'cohort_metadata' in c else c['branches']
        if mode=='Group': opts=[b+' / '+g for b in cohorts for g in c.get('groups',{}).get(b,{'All':c['branches'][b]})]
        elif mode=='Faculty': opts=sorted(faculty_names(c).values(),key=faculty_key) or ['(no faculty listed)']
        elif mode=='Master': opts=['All rooms']
        else: opts=list(cohorts if mode=='Branch' else c['rooms'])
        self.choose.configure(values=opts)
        if self.choice.get() not in opts:
            self.choice.set(opts[0])
        self.render()
    def shown(self,info,a):
        mode=self.mode.get(); choice=self.choice.get(); course=info[a['course']]
        if mode=='Branch': return choice in course['branches']
        if mode=='Group': return tuple(choice.split(' / ',1)) in course['audience']
        if mode=='Faculty': return faculty_key(choice) in course['faculty']
        if mode=='Classroom': return a['room']==choice
        return True
    def grid_data(self):
        c=self.generated_config; info=self.editor.courses
        hours = display_hours(c)
        cells={(d,h):[] for d in c.get('days', DAYS) for h in hours}
        for a in self.result['schedule']:
            if not self.shown(info,a): continue
            for key in span(a['day'],a['hour'],info[a['course']]['duration']):
                if key in cells: cells[key].append((a['course'],a['room']))
        for items in cells.values(): items.sort()
        return c,hours,cells
    def render(self):
        cv = self.canvas
        if not self.result:
            cv.delete('all')
            x, y = cv.winfo_width() / 2, max(54, cv.winfo_height() / 2 - 20)
            cv.create_text(x, y, text='No timetable open', fill=INK, font=(self.ui_font, 19, 'bold'))
            cv.create_text(x, y + 36, text='Generate from your courses or open a saved timetable.',
                           fill=MUTED, font=(self.ui_font, 10))
            return
        self.cancel_drag()
        self.grid_bounds.clear()
        self.cards.clear()
        c,hours,cells=self.grid_data(); cv.delete('all'); days=c.get('days', DAYS)
        left = 96
        w = max(150, (cv.winfo_width() - left) // len(days))
        y = 38
        palette = [('#dcebe7', '#378277'), ('#e6edf8', '#5d75a8'), ('#f7ebdb', '#9b713a'),
                   ('#eee6f4', '#826594'), ('#f5e6eb', '#9c6579'), ('#e8eee0', '#6e8153')]
        colors = {course['name']: palette[i % len(palette)] for i, course in enumerate(c['courses'])}
        info=self.editor.courses; open_time=teaching_time(c)
        total=num(sum(info[a['course']]['duration'] for a in self.result['schedule'] if self.shown(info,a)))
        placements = {
            (a['course'], a['room'], day, hour): i
            for i, a in enumerate(self.editor.schedule)
            for day, hour in span(a['day'], a['hour'], info[a['course']]['duration'])
        }
        self.summary.set(f'All weeks · {self.choice.get()} · {total} hours in view · '
                         f'{num(sum(self.editor.remaining().values()))} unplaced hours')
        if self.active_week:
            one_off_count = sum(a.get('one_off', False) for a in self.editor.schedule if self.shown(info, a))
            cleared = ' · Recurring classes cleared' if self.active_week in self.cleared_weeks else ''
            self.summary.set(f'{self.week_choice.get()} only · {self.choice.get()} · {one_off_count} one-off classes in view{cleared}')
        for j,d in enumerate(['Time']+days):
            x=0 if j==0 else left+(j-1)*w; width=left if j==0 else w
            cv.create_rectangle(x, 0, x+width, 38, fill='#e0eaed', outline=LINE)
            stamp = c.get('calendar_days', {}).get(d)
            label = f'{d} · {dt.date.fromisoformat(stamp):%d %b}' if stamp else d
            cv.create_text(x+width/2, 19, text=label, fill=INK, font=(self.ui_font, 10, 'bold'))
        for h in hours:
            lunch = 12 <= h < 14
            height = max(34, max(len(cells[d,h]) for d in days)*45+8)
            cv.create_rectangle(0,y,left,y+height,fill='#f3f7f8',outline=LINE)
            cv.create_text(left/2,y+height/2,text=f'{clock(h)}–{clock(h+.5)}',font=(self.ui_font,9),fill=MUTED)
            for j,d in enumerate(days):
                x=left+j*w
                closed = (d,h) not in open_time or (self.active_week and d not in c['calendar_days'])
                cv.create_rectangle(x,y,x+w,y+height,fill='#e9eff1' if closed else SURFACE,outline=LINE)
                self.grid_bounds[d,h] = (x, y, x+w, y+height)
                if closed:
                    cv.create_text(x+w/2,y+height/2,text='Lunch' if lunch else 'Closed',fill=MUTED,font=(self.ui_font,9))
                for k,(course,room) in enumerate(cells[d,h]):
                    yy = y + 5 + k * 45
                    index = placements[course, room, d, h]
                    fill, stripe = colors[course]
                    one_off = self.editor.schedule[index].get('one_off')
                    if one_off:
                        fill, stripe = '#f9e9be', '#9b713a'
                    title = course
                    while self.card_font.measure(title) > w - 24 and len(title) > 2:
                        title = title[:-2].rstrip() + '…'
                    items = (
                        cv.create_rectangle(x+5, yy, x+w-5, yy+39, fill=fill, outline=''),
                        cv.create_rectangle(x+5, yy, x+8, yy+39, fill=stripe, outline=''),
                        cv.create_text(x+13, yy+5, text=title, anchor='nw', font=self.card_font, fill=INK),
                        cv.create_text(x+13, yy+21, text=f'{room} · One-off' if one_off else room,
                                       anchor='nw', font=(self.ui_font,9), fill=MUTED),
                    )
                    for item in items:
                        self.cards[item] = index
            y+=height
        cv.configure(scrollregion=(0,0,left+w*len(days),y))

    def grid_slot(self, x, y):
        x, y = self.canvas.canvasx(x), self.canvas.canvasy(y)
        return next((slot for slot, (left, top, right, bottom) in self.grid_bounds.items()
                     if left <= x < right and top <= y < bottom), None)

    def card_at(self, x, y):
        cv = self.canvas
        x, y = cv.canvasx(x), cv.canvasy(y)
        return next((self.cards[item] for item in reversed(cv.find_overlapping(x, y, x, y))
                     if item in self.cards), None)

    def press_grid(self, event):
        if self.busy or not self.editor:
            return
        slot = self.grid_slot(event.x, event.y)
        if slot is None:
            return
        index = self.card_at(event.x, event.y)
        self.canvas.focus_set()
        self.drag = dict(slot=slot, index=index, x=event.x, y=event.y, moved=False, target=None)

    def drop_target(self, event):
        cv = self.canvas
        if not (0 <= event.x < cv.winfo_width() and 0 <= event.y < cv.winfo_height()):
            return None
        target = self.grid_slot(event.x, event.y)
        if target is None:
            return None
        assignment = self.editor.schedule[self.drag['index']]
        offset = self.drag['slot'][1] - assignment['hour']
        return target[0], num(target[1] - offset)

    def drop_conflicts(self, index, day, hour):
        if self.active_week and day not in self.generated_config['calendar_days']:
            return ['Choose a day inside the semester.']
        assignment = self.editor.schedule[index]
        conflicts, rooms = self.editor.availability(assignment['course'], day, hour, index, detailed=True)
        return conflicts + rooms[assignment['room']]

    def drag_grid(self, event):
        drag = self.drag
        if drag is None:
            return
        if not drag['moved'] and max(abs(event.x - drag['x']), abs(event.y - drag['y'])) < 6:
            return
        drag['moved'] = True
        if drag['index'] is None:
            return
        self.preview_drop(event)
        if self.drag_scroll is not None:
            self.after_cancel(self.drag_scroll)
        self.drag_scroll = self.after(120, self.scroll_during_drag, event)

    def scroll_during_drag(self, event):
        self.drag_scroll = None
        cv = self.canvas
        width, height = cv.winfo_width(), cv.winfo_height()
        if not (0 <= event.x < width and 0 <= event.y < height):
            return
        dx = (event.x >= width - 24) - (event.x < 24)
        dy = (event.y >= height - 24) - (event.y < 24)
        if dx or dy:
            cv.xview_scroll(dx, 'units')
            cv.yview_scroll(dy, 'units')
            self.preview_drop(event)
            self.drag_scroll = self.after(120, self.scroll_during_drag, event)

    def preview_drop(self, event):
        drag = self.drag
        cv = self.canvas
        target = self.drop_target(event)
        exchange = self.card_at(event.x, event.y) if target is not None else None
        preview = target, exchange
        if preview != drag['target']:
            drag['target'] = preview
            cv.delete('drop-preview')
            if target is None:
                self.status.set('Drag to a day and time in the timetable.')
            else:
                day, hour = target
                assignment = self.editor.schedule[drag['index']]
                course = self.editor.courses[assignment['course']]
                reasons = self.drop_conflicts(drag['index'], day, hour)
                colour = '#a33131' if reasons else '#167044'
                for slot in span(day, hour, course['duration']) | {self.grid_slot(event.x, event.y)}:
                    if slot in self.grid_bounds:
                        left, top, right, bottom = self.grid_bounds[slot]
                        cv.create_rectangle(left+2, top+2, right-2, bottom-2, outline=colour,
                                            width=3, tags='drop-preview')
                if reasons:
                    hint = reasons[0]
                elif exchange is not None and exchange != drag['index']:
                    hint = 'Release for room and swap options.'
                elif self.active_week:
                    hint = 'Release to move this class for the selected week.'
                else:
                    hint = f'Release to move in {assignment["room"]}.'
                self.status.set(f'{day} {clock(hour)} · {hint}')

    def cancel_drag(self, event=None):
        if self.drag and self.drag['moved'] and event is not None:
            self.status.set('Move cancelled.')
        if self.drag_scroll is not None:
            self.after_cancel(self.drag_scroll)
            self.drag_scroll = None
        self.drag = None
        self.canvas.delete('drop-preview')

    def release_grid(self, event):
        drag = self.drag
        if drag is None:
            return
        index = drag['index']
        target = self.drop_target(event) if drag['moved'] and index is not None else None
        self.cancel_drag()
        if self.busy:
            return
        if not drag['moved']:
            day, hour = drag['slot']
            self.manual(index=index, day=day, hour=hour)
        elif target is not None:
            assignment = self.editor.schedule[index]
            day, hour = target
            if self.active_week:
                if day not in self.generated_config['calendar_days']:
                    self.status.set('Choose a day inside the semester.')
                    return
                exchange = self.card_at(event.x, event.y)
                if exchange is not None and exchange != index:
                    MoveDialog(self, index, (day, hour, assignment['room']), exchange=exchange)
                    return
                if target == (assignment['day'], assignment['hour']):
                    return
                try:
                    self.edit_week_meetings({index: (day, hour, assignment['room'])})
                except ValueError as error:
                    self.status.set('Class stayed in place. ' + str(error))
                    MoveDialog(self, index, (day, hour, assignment['room']))
                else:
                    self.status.set(f'Class moved to {day} at {clock(hour)} for this week only.')
                return
            exchange = self.card_at(event.x, event.y)
            if exchange is not None and exchange != index:
                MoveDialog(self, index, (day, hour, assignment['room']), exchange=exchange)
                return
            if (day, hour) == (assignment['day'], assignment['hour']):
                self.status.set('Class is already at this time.')
                return
            try:
                self.edit_recurring(self.editor.place, assignment['course'], day, hour, assignment['room'], index)
            except ValueError as error:
                self.status.set('Class stayed in place. ' + str(error))
                MoveDialog(self, index, (day, hour, assignment['room']))
                return
            self.refresh_edit()
            self.status.set(f'Moved {assignment["course"]} to {day} at {clock(hour)} in {assignment["room"]}.')
        elif index is not None:
            self.status.set('Class stayed in place. Drop onto a timetable cell to move it.')

    def refresh_edit(self):
        self.generated_config = self.editor.config
        self.result['schedule']=self.editor.schedule
        reference = self.recurring or self.editor
        remaining=reference.remaining(); errors=validate(reference.config,reference.schedule)
        self.stats_text.configure(state='normal'); self.stats_text.delete('1.0','end')
        self.stats_text.insert('end',('COMPLETE — all constraints passed' if not errors else 'DRAFT — missing lectures')+'\n\n'+ '\n'.join(errors)+'\n\n'+ '\n'.join(f'{k}: {v}' for k,v in quality(reference.config,reference.schedule).items())); self.stats_text.configure(state='disabled')
        self.status.set(f'{num(sum(remaining.values()))} hours still to place; no conflicting placements.')
        self.update_choices()
    def install_editor(self,config,schedule):
        previous = {(a['course'], a['day'], a['hour']): a.get('meeting_id')
                    for a in self.recurring.schedule} if self.recurring else {}
        schedule = identify_meetings([dict(a, meeting_id=previous.get((a['course'], a['day'], a['hour'])))
                                      for a in schedule])
        editor = ScheduleEditor(config, schedule)
        check_one_offs(config, schedule, self.one_offs, self.semester,
                       cleared_weeks=self.cleared_weeks, week_changes=self.week_changes)
        self.recurring = editor
        self.week_history.clear()
        self.update_weeks()
        self.tabs.select(self.output)
    def blank(self):
        if self.busy: return
        if self.result and not messagebox.askyesno('Replace timetable','Start a blank timetable? Unsaved changes will be lost.'): return
        try:
            config = self.config()
            self.one_offs = []
            self.week_changes = {}
            self.cleared_weeks.clear()
            self.week_history.clear()
            self.install_editor(config, [])
        except Exception as e: messagebox.showerror('Configuration error',str(e))
    def undo(self):
        if self.busy or not self.recurring:
            return
        if self.active_week:
            history = self.week_history.get(self.active_week)
            if history:
                before, was_cleared, before_edits = history[-1]
                _, other = self.split_week_events()
                events = other + before
                cleared_weeks = (self.cleared_weeks | {self.active_week} if was_cleared else
                                 self.cleared_weeks - {self.active_week})
                changes = self.week_changes.copy()
                stamp = self.active_week.isoformat()
                if before_edits:
                    changes[stamp] = before_edits
                else:
                    changes.pop(stamp, None)
                try:
                    check_one_offs(self.recurring.config, self.recurring.schedule, events, self.semester,
                                   cleared_weeks=cleared_weeks, week_changes=changes)
                except ValueError as error:
                    messagebox.showerror('Cannot undo one-off change', str(error))
                    return
                self.one_offs = events
                self.cleared_weeks = cleared_weeks
                self.week_changes = changes
                history.pop()
                self.show_week()
        elif self.recurring.history:
            config, schedule = self.recurring.history[-1]
            try:
                check_one_offs(config, schedule, self.one_offs, self.semester,
                               cleared_weeks=self.cleared_weeks, week_changes=self.week_changes)
            except ValueError as error:
                messagebox.showerror('Cannot undo recurring edit', str(error))
                return
            self.recurring.undo()
            self.refresh_edit()
    def save_schedule(self):
        if not self.recurring: return
        p=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('JSON','*.json')]);
        if p:
            data = dict(config=self.recurring.config, schedule=self.recurring.schedule, one_offs=self.one_offs)
            if self.week_changes:
                data['week_changes'] = self.week_changes
            if self.cleared_weeks:
                data['cleared_weeks'] = [week.isoformat() for week in sorted(self.cleared_weeks)]
            if self.semester[0]:
                data['semester'] = [day.isoformat() for day in self.semester]
            Path(p).write_text(json.dumps(data, indent=2))
            self.status.set('Timetable saved.')
    def open_schedule(self):
        if self.busy: return
        p=filedialog.askopenfilename(filetypes=[('JSON','*.json')]);
        if p:
            try:
                data = json.loads(Path(p).read_text())
                config, schedule = data['config'], identify_meetings(data['schedule'])
                semester = tuple(map(dt.date.fromisoformat, data['semester'])) if 'semester' in data else (None, None)
                events = data.get('one_offs', [])
                changes = data.get('week_changes', {})
                cleared_weeks = {monday(dt.date.fromisoformat(week)) for week in data.get('cleared_weeks', [])}
                self.check_date_range(*semester)
                recurring = ScheduleEditor(config, schedule)
                check_one_offs(config, schedule, events, semester, cleared_weeks=cleared_weeks, week_changes=changes)
                self.load_config(config)
                self.recurring, self.semester, self.one_offs = recurring, semester, events
                self.week_changes = changes
                self.cleared_weeks = cleared_weeks
                self.week_history.clear()
                self.active_week = None
                self.edit_scope.set('week')
                self.week_choice.set('Choose a week')
                self.update_weeks()
                self.tabs.select(self.output)
            except Exception as e: messagebox.showerror('Cannot open timetable',str(e))
    def manual(self, index=None, day=None, hour=None, new_course=False, destination=None):
        if self.busy:
            return
        ed = self.editor
        if self.active_week:
            if ed is None:
                messagebox.showinfo('No timetable', 'Generate, open, or start a blank timetable first.')
                return
            if index is None:
                if day and day not in ed.config['calendar_days']:
                    self.status.set('Choose a day inside the semester.')
                    return
                new_course = True
        if ed is None:
            if not new_course:
                messagebox.showinfo('No timetable', 'Generate, open, or start a blank timetable first.')
                return
            try:
                ed = ScheduleEditor(self.config())
            except ValueError as error:
                messagebox.showerror('Invalid configuration', str(error))
                return
        config = ed.config
        original = ed.schedule[index] if index is not None else None
        dated = self.active_week is not None
        days = list(config['calendar_days']) if dated else config.get('days', DAYS)
        hours = config.get('hours', HOURS)
        if dated and not days:
            messagebox.showinfo('No teaching days', 'This week has no teaching days within the semester.')
            return
        win = tk.Toplevel(self)
        win.title('Add one-off class' if new_course and dated else 'New course' if new_course else
                  'Edit lecture / room availability' if original else 'Place lecture / room availability')
        win.transient(self)
        win.geometry('850x680' if new_course else '850x580')
        win.minsize(680, 540)
        win.grab_set()
        panel = ttk.Frame(win, padding=12)
        panel.pack(fill='both', expand=True)
        fields = ttk.Frame(panel)
        fields.pack(fill='x')

        def field(label, value, values=None):
            var = tk.StringVar(value=value)
            row = ttk.Frame(fields)
            row.pack(fill='x', pady=2)
            ttk.Label(row, text=label, width=28).pack(side='left')
            widget = (ttk.Entry(row, textvariable=var) if values is None else
                      ttk.Combobox(row, textvariable=var, values=values, state='readonly'))
            widget.pack(side='left', fill='x', expand=True)
            return var, widget

        mode, choice = self.mode.get(), self.choice.get()
        if new_course:
            cohort, _, group = choice.partition(' / ') if mode == 'Group' else (choice, '', '')
            if mode not in ('Branch', 'Group') or cohort not in config['branches']:
                cohort = next(iter(config['branches']))
            kinds = sorted({config.get('room_types', {}).get(room, 'classroom') for room in config['rooms']})
            course, name_entry = field('Course name', '')
            cohorts, _ = field('Cohorts (comma-separated)', cohort)
            selected_groups = json.dumps({cohort: [group]}) if group and cohort in config.get('groups', {}) else ''
            groups, _ = field('Groups (optional JSON)', selected_groups)
            duration, _ = field('Duration (hours)', '1')
            weekly = tk.StringVar()
            if not dated:
                weekly, _ = field('Weekly hours (blank = one meeting)', '')
            teachers, _ = field('Faculty (; separated)', choice if mode == 'Faculty' and faculty_key(choice) in faculty_names(config) else '')
            room_type, _ = field('Room type', 'classroom' if 'classroom' in kinds else kinds[0], kinds)
            electives, _ = field('Elective cohorts (optional)', '')
            course_fields = (cohorts, groups, duration, weekly, teachers, room_type, electives)
            name_entry.focus_set()
        else:
            choices = [original['course']] if dated else list(ed.courses)
            remaining = ed.remaining()
            preferred = [name for name in choices
                         if self.shown(ed.courses, {'course': name, 'room': choice})]
            pending = [name for name in preferred if name in remaining]
            default = original['course'] if original else next(iter(pending or preferred or remaining or choices))
            if original is None and day is not None and hour is not None:
                for name in pending:
                    conflicts, rooms = ed.availability(name, day, hour)
                    options = [rooms[choice]] if mode == 'Classroom' and choice in rooms else rooms.values()
                    if not conflicts and any(not reasons for reasons in options):
                        default = name
                        break
            course, _ = field('Course', default, choices)
            course_fields = ()

        selected_day = destination[0] if destination else original['day'] if original else day if day in days else days[0]
        day_var, _ = field('Day', selected_day, days)
        start = destination[1] if destination else original['hour'] if original else hour if hour is not None else hours[0]
        hour_var, _ = field('Start time', clock(start), [clock(value) for value in sorted({t for _, t in teaching_time(config)})])
        info = tk.StringVar()
        info_label = ttk.Label(panel, textvariable=info, wraplength=780)
        info_label.pack(fill='x', pady=(6, 3))

        bar = ttk.Frame(panel)
        bar.pack(side='bottom', fill='x', pady=(6, 0))
        detail_box = ttk.Frame(panel)
        detail_box.pack(side='bottom', fill='x', pady=(5, 0))
        details = tk.Text(detail_box, height=5, wrap='word', font=(self.ui_font, 10),
                          state='disabled', padx=6, pady=4, relief='flat')
        detail_scroll = ttk.Scrollbar(detail_box, orient='vertical', command=details.yview)
        details.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side='right', fill='y')
        details.pack(side='left', fill='x', expand=True)
        room_list = ttk.Frame(panel)
        room_list.pack(fill='both', expand=True)
        tree = ttk.Treeview(room_list, columns=('room', 'seats', 'status'), show='headings', selectmode='browse', height=4)
        for column, label, width in [('room', 'Room', 135), ('seats', 'Seats', 60), ('status', 'Availability / reason', 530)]:
            tree.heading(column, text=label)
            tree.column(column, width=width, stretch=column == 'status')
        tree.tag_configure('free', foreground='#167044')
        tree.tag_configure('blocked', foreground='#a33131')
        scrollbar = ttk.Scrollbar(room_list, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        tree.pack(side='left', fill='both', expand=True)
        def wrap_details(event):
            info_label.configure(wraplength=event.width - 24)

        panel.bind('<Configure>', wrap_details)
        room_reasons = {}
        conflicts = []
        draft = None

        def parse_course():
            meeting_hours = num(duration.get())
            selection = json.loads(groups.get()) if groups.get().strip() else {}
            if not isinstance(selection, dict) or any(
                not isinstance(names, list) or not all(isinstance(name, str) for name in names)
                for names in selection.values()
            ):
                raise ValueError('Groups must map cohort names to lists of group names.')
            return dict(name=course.get().strip(),
                        branches=[name.strip() for name in cohorts.get().split(',') if name.strip()],
                        duration=meeting_hours, hours=num(weekly.get().strip() or meeting_hours),
                        faculty=split_faculty(teachers.get()),
                        room_type=room_type.get(), groups=selection,
                        elective_cohorts=[name.strip() for name in electives.get().split(',') if name.strip()])

        def show_room(*_):
            selection = tree.selection()
            room = selection[0] if selection else None
            reasons = room_reasons.get(room, [])
            lines = ['Placement conflicts', *[f'• {reason}' for reason in conflicts]] if conflicts else []
            if room in room_reasons:
                lines.extend([f'{room} · ' + ('Room unavailable' if reasons else 'Room suitable'),
                              *[f'• {reason}' for reason in reasons]])
            details.configure(state='normal')
            details.delete('1.0', 'end')
            details.insert('1.0', '\n'.join(lines))
            details.configure(state='disabled')
            save.state(['!disabled' if room in room_reasons and not (conflicts or reasons) else 'disabled'])
            if original and not dated:
                can_move = room in room_reasons and course.get() == original['course']
                move_options.state(['!disabled' if can_move else 'disabled'])

        def update(*_):
            nonlocal draft, conflicts
            previous = tree.selection()
            tree.delete(*tree.get_children())
            room_reasons.clear()
            conflicts = []
            try:
                if new_course and not course.get().strip():
                    info.set('Enter a course name to check room availability.')
                    show_room()
                    return
                draft = parse_course() if new_course else None
                active = ed.preview_course(draft) if new_course else ed
                name = draft['name'] if new_course else course.get()
                conflicts, rooms = active.availability(name, day_var.get(), parse_clock(hour_var.get()),
                                                       index, detailed=True)
            except (ValueError, TypeError) as error:
                info.set(str(error))
                show_room()
                return
            course_info = active.courses[name]
            free = [room for room, reasons in rooms.items() if not (reasons or conflicts)]
            selected_time = parse_clock(hour_var.get())
            ends = selected_time + course_info['duration']
            summary = (f"{day_var.get()} {clock(selected_time)}–{clock(ends)} · "
                       f"{course_info['students']} students · {len(free)} rooms available")
            if dated:
                summary = f"{config['calendar_days'][day_var.get()]} · {summary}"
            info.set(summary + (' · See placement conflicts below' if conflicts else ''))
            for room, reasons in rooms.items():
                room_reasons[room] = reasons
                status = '; '.join(reasons) if reasons else 'Placement blocked' if conflicts else 'Available'
                tree.insert('', 'end', iid=room, values=(room, config['rooms'][room], status),
                            tags=('free' if room in free else 'blocked',))
            preferred_room = previous[0] if previous else original['room'] if original else choice if mode == 'Classroom' else None
            room = preferred_room if preferred_room in (free or room_reasons) else next(iter(free or room_reasons), None)
            if room is not None:
                tree.selection_set(room)
                tree.see(room)
            show_room()

        def commit():
            room = tree.selection()[0]
            day, hour = day_var.get(), parse_clock(hour_var.get())
            try:
                if dated:
                    if new_course:
                        self.add_one_off(draft, day, hour, room)
                    else:
                        self.edit_week_meetings({index: (day, hour, room)})
                elif new_course:
                    self.edit_recurring(ed.add_course, draft, day, hour, room)
                else:
                    self.edit_recurring(ed.place, course.get(), day, hour, room, index)
            except ValueError as error:
                messagebox.showerror('Placement blocked', str(error), parent=win)
                return
            if self.editor is None:
                self.install_editor(ed.config, ed.schedule)
            if not dated:
                self.refresh_edit()
            win.destroy()

        def remove():
            scope = 'this week only' if dated else 'all weeks'
            if messagebox.askyesno('Delete lecture', f'Remove this lecture for {scope}?', parent=win):
                if dated:
                    self.edit_week_meetings({index: None})
                else:
                    self.edit_recurring(ed.remove, index)
                    self.refresh_edit()
                win.destroy()

        def open_new_course():
            selected_day = day_var.get()
            selected_hour = parse_clock(hour_var.get())
            if original and hour is not None and selected_day == original['day'] and selected_hour == start:
                selected_hour = hour
            win.destroy()
            self.manual(day=selected_day, hour=selected_hour, new_course=True)

        def resolve_move():
            destination = (day_var.get(), parse_clock(hour_var.get()), tree.selection()[0])
            win.destroy()
            MoveDialog(self, index, destination)

        save = ttk.Button(bar, text='Save placement', command=commit, style='Accent.TButton')
        save.pack(side='right')
        ttk.Button(bar, text='Cancel', command=win.destroy).pack(side='right', padx=5)
        if not new_course:
            ttk.Button(bar, text='Add one-off class' if dated else 'New course', command=open_new_course).pack(side='left')
        if original:
            ttk.Button(bar, text='Delete lecture', command=remove).pack(side='left', padx=5)
        if original:
            move_options = ttk.Button(bar, text='Move options…', command=resolve_move)
            move_options.pack(side='left')
        tree.bind('<<TreeviewSelect>>', show_room)
        for var in (course, day_var, hour_var, *course_fields):
            var.trace_add('write', update)
        update()
    def export(self):
        if not self.result: return
        c,hours,cells=self.grid_data(); p=filedialog.asksaveasfilename(defaultextension='.csv',filetypes=[('CSV','*.csv')]); open_time=teaching_time(c)
        if p:
            with open(p,'w',newline='',encoding='utf-8-sig') as f:
                days = c.get('days', DAYS)
                dates = c.get('calendar_days', {})
                if self.active_week:
                    days = [day for day in days if day in dates]
                writer=csv.writer(f); writer.writerow(['Time']+[f'{d} {dates[d]}' if d in dates else d for d in days])
                for h in hours: writer.writerow([f'{clock(h)}–{clock(h+.5)}']+['LUNCH' if 12<=h<14 else 'CLOSED' if (d,h) not in open_time else ' | '.join(f'{course} ({room})' for course,room in cells[d,h]) for d in days])
            self.status.set('CSV exported.')

    def export_everything(self):
        if self.busy: return
        if not self.editor:
            messagebox.showinfo('No timetable','Generate or open a timetable first.'); return
        remaining=num(sum(self.recurring.remaining().values()))
        if remaining and not messagebox.askyesno('Incomplete timetable',f'{remaining} hours are not placed yet. Export this draft anyway?'): return
        dates = self.semester
        if self.active_week:
            dates = (max(self.active_week, dates[0]), min(self.active_week + dt.timedelta(days=6), dates[1]))

        def export_range(start, end):
            folder = filedialog.askdirectory(title='Save the exports in')
            if not folder:
                return False
            snapshot = (self.generated_config, self.editor.schedule) if self.active_week else None
            target = export_all(self.recurring.config, self.recurring.schedule, folder, start, end,
                                one_offs=self.one_offs, cleared_weeks=self.cleared_weeks,
                                week_changes=self.week_changes, week_view=snapshot)
            self.status.set(f'Exported to {target}')
            return True

        self.date_dialog('Export timetable', 'Room workbook dates (YYYY-MM-DD). Other exports use the week shown.',
                         dates, 'Choose folder and export', export_range, required=bool(self.active_week))

    @staticmethod
    def check_date_range(start, end, required=False):
        if bool(start) != bool(end) or (required and not start):
            raise ValueError('Enter both a start and an end date.')
        if start and not 0 <= (end - start).days <= 370:
            raise ValueError('The end date must be within a year after the start date.')

    def date_dialog(self, title, message, dates, action, callback, required=False, labels=('First date', 'Last date')):
        win = tk.Toplevel(self)
        win.title(title)
        win.transient(self)
        win.grab_set()
        ttk.Label(win, text=message, padding=12, wraplength=440).grid(row=0, column=0, columnspan=2, sticky='w')
        entries = []
        for row, (label, value) in enumerate(zip(labels, dates), 1):
            ttk.Label(win, text=label).grid(row=row, column=0, sticky='w', padx=12, pady=5)
            var = tk.StringVar(value=value.isoformat() if value else '')
            entries.append(var)
            entry = ttk.Entry(win, textvariable=var, width=16)
            entry.grid(row=row, column=1, padx=12, pady=5)
            if row == 1:
                entry.focus_set()

        def run():
            try:
                start, end = (dt.date.fromisoformat(v.get().strip()) if v.get().strip() else None for v in entries)
                self.check_date_range(start, end, required)
                if callback(start, end) is not False:
                    win.destroy()
            except (ValueError, OSError) as error:
                messagebox.showerror(title, str(error), parent=win)

        ttk.Button(win, text=action, command=run, style='Accent.TButton').grid(
            row=3, column=0, columnspan=2, sticky='e', padx=12, pady=12)
        ttk.Button(win, text='Cancel', command=win.destroy).grid(row=3, column=0, sticky='w', padx=12)
        win.bind('<Return>', lambda event: run())
        win.bind('<Escape>', lambda event: win.destroy())

if __name__=='__main__':
    App().mainloop()
