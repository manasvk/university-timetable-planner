import csv
import json
import threading
import queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from scheduler import prepare, solve, validate, quality, DAYS, HOURS, slots_for
from editing import ScheduleEditor


class Editor(ttk.Frame):
    def __init__(self, parent, columns, widths):
        super().__init__(parent, padding=10)
        self.columns = columns
        self.tree = ttk.Treeview(self, columns=columns, show='headings', selectmode='browse', height=10)
        for c,w in zip(columns,widths):
            self.tree.heading(c,text=c); self.tree.column(c,width=w,minwidth=65)
        scroll=ttk.Scrollbar(self,orient='vertical',command=self.tree.yview)
        horizontal=ttk.Scrollbar(self,orient='horizontal',command=self.tree.xview); horizontal.grid(row=1,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=scroll.set,xscrollcommand=horizontal.set)
        self.tree.grid(row=0,column=0,sticky='nsew'); scroll.grid(row=0,column=1,sticky='ns')
        bar=ttk.Frame(self); bar.grid(row=2,column=0,sticky='w',pady=8)
        for name,cmd in [('Add',self.add),('Edit',self.edit),('Remove',self.remove)]:
            ttk.Button(bar,text=name,command=cmd).pack(side='left',padx=(0,6))
        self.columnconfigure(0,weight=1); self.rowconfigure(0,weight=1)
        self.tree.bind('<Double-1>',lambda e:self.edit())
    def rows(self):
        return [self.tree.item(i,'values') for i in self.tree.get_children()]
    def load(self,rows):
        for i in self.tree.get_children(): self.tree.delete(i)
        for row in rows: self.tree.insert('', 'end',values=row)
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
        if row: self.tree.insert('','end',values=row)
    def edit(self):
        ids=self.tree.selection()
        if ids:
            row=self.dialog(self.tree.item(ids[0],'values'))
            if row: self.tree.item(ids[0],values=row)
    def remove(self):
        for i in self.tree.selection(): self.tree.delete(i)


class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('University Timetable Planner'); self.geometry('1200x800'); self.minsize(850,650)
        self.configure(bg='#eef2f7'); self.result=None; self.generated_config=None; self.editor=None; self.events=queue.Queue(); self.busy=False
        style=ttk.Style(self); style.theme_use('clam'); style.configure('TFrame',background='#eef2f7'); style.configure('TLabel',background='#eef2f7',foreground='#23364b',font=('Segoe UI',10)); style.configure('TButton',font=('Segoe UI',10),padding=7); style.configure('Treeview',rowheight=29,font=('Segoe UI',10)); style.configure('Treeview.Heading',font=('Segoe UI',10,'bold')); style.configure('TNotebook.Tab',padding=(16,9)); style.configure('Accent.TButton',background='#2359ad',foreground='white',font=('Segoe UI',11,'bold')); style.map('Accent.TButton',background=[('active','#17478e'),('disabled','#8898ad')])
        header=tk.Frame(self,bg='#172c46'); header.pack(fill='x'); tk.Label(header,text='University Timetable Planner',font=('Segoe UI',23,'bold'),bg='#172c46',fg='white').pack(anchor='w',padx=22,pady=(14,2)); tk.Label(header,text='Shared courses  /  Room allocation  /  Conflict-free scheduling',font=('Segoe UI',11),bg='#172c46',fg='#c8d7ec').pack(anchor='w',padx=24,pady=(0,15))
        toolbar=ttk.Frame(self,padding=10); toolbar.pack(fill='x')
        for label,cmd in [('Load JSON',self.load_file),('Save JSON',self.save_file),('Load example',self.load_example)]: ttk.Button(toolbar,text=label,command=cmd).pack(side='left',padx=4)
        self.generate_button=ttk.Button(toolbar,text='Generate timetable',style='Accent.TButton',command=self.generate); self.generate_button.pack(side='right',padx=4)
        self.status=tk.StringVar(value='Ready'); ttk.Label(self,textvariable=self.status,padding=(14,6)).pack(side='bottom',fill='x')
        self.tabs=ttk.Notebook(self); self.tabs.pack(fill='both',expand=True,padx=12,pady=(0,8))
        setup=ttk.Frame(self.tabs,padding=12); self.tabs.add(setup,text='1  Configure')
        pair=ttk.Frame(setup); pair.pack(fill='both',expand=True); pair.columnconfigure(0,weight=1); pair.columnconfigure(1,weight=1); pair.rowconfigure(1,weight=1)
        ttk.Label(pair,text='Branches and student counts',font=('Segoe UI',13,'bold')).grid(row=0,column=0,sticky='w'); ttk.Label(pair,text='Classrooms and capacities',font=('Segoe UI',13,'bold')).grid(row=0,column=1,sticky='w')
        self.branches=Editor(pair,['Branch','Students','Groups (JSON)'],[150,75,160]); self.branches.grid(row=1,column=0,sticky='nsew'); self.rooms=Editor(pair,['Room','Seats','Type'],[190,85,90]); self.rooms.grid(row=1,column=1,sticky='nsew')
        ttk.Label(setup,text='Courses — enter shared courses once, with comma-separated branches',font=('Segoe UI',13,'bold')).pack(anchor='w',pady=(8,0))
        self.courses=Editor(setup,['Course','Branches (comma-separated)','Hours','Enrolment (optional)','Student IDs (optional)','Duration','Room type','Groups (JSON)','Allowed rooms'],[180,170,65,80,100,65,85,130,130]); self.courses.pack(fill='both',expand=True)
        settings=ttk.Frame(setup); settings.pack(fill='x'); self.days=tk.StringVar(); self.hours=tk.StringVar(); self.seconds=tk.StringVar(value='15')
        for label,var,width in [('Days',self.days,45),('Start hours',self.hours,23),('Search seconds',self.seconds,6)]:
            ttk.Label(settings,text=label).pack(side='left',padx=(6,3)); ttk.Entry(settings,textvariable=var,width=width).pack(side='left')
        ttk.Label(setup,text='Session duration in hours. Lunch 12–14 and Friday after 12 are blocked. Double-click rows to edit.').pack(anchor='w',pady=5)
        self.output=ttk.Frame(self.tabs,padding=12); self.tabs.add(self.output,text='2  Timetable')
        top=ttk.Frame(self.output); top.pack(fill='x'); self.mode=tk.StringVar(value='Branch'); self.choice=tk.StringVar(); self.modebox=ttk.Combobox(top,textvariable=self.mode,values=['Branch','Group','Classroom','Master'],state='readonly',width=13); self.modebox.pack(side='left'); self.modebox.bind('<<ComboboxSelected>>',lambda e:self.update_choices()); self.choose=ttk.Combobox(top,textvariable=self.choice,state='readonly',width=22); self.choose.pack(side='left',padx=8); self.choose.bind('<<ComboboxSelected>>',lambda e:self.render()); ttk.Button(top,text='Export CSV',command=self.export).pack(side='right')
        editbar=ttk.Frame(self.output); editbar.pack(fill='x',pady=5)
        for label,cmd in [('Blank timetable',self.blank),('Add / check rooms',self.manual),('Undo',self.undo),('Save timetable',self.save_schedule),('Open timetable',self.open_schedule)]: ttk.Button(editbar,text=label,command=cmd).pack(side='left',padx=3)
        self.summary=tk.StringVar(value='Generate a timetable to begin.'); ttk.Label(self.output,textvariable=self.summary,font=('Segoe UI',12,'bold')).pack(anchor='w',pady=12)
        holder=ttk.Frame(self.output); holder.pack(fill='both',expand=True); self.canvas=tk.Canvas(holder,bg='white',highlightthickness=0); sy=ttk.Scrollbar(holder,orient='vertical',command=self.canvas.yview); sx=ttk.Scrollbar(holder,orient='horizontal',command=self.canvas.xview); self.canvas.configure(yscrollcommand=sy.set,xscrollcommand=sx.set); self.canvas.grid(row=0,column=0,sticky='nsew'); sy.grid(row=0,column=1,sticky='ns'); sx.grid(row=1,column=0,sticky='ew'); holder.rowconfigure(0,weight=1); holder.columnconfigure(0,weight=1); self.canvas.bind('<Configure>',lambda e:self.render())
        self.stats=ttk.Frame(self.tabs,padding=15); self.tabs.add(self.stats,text='3  Statistics'); self.stats_text=tk.Text(self.stats,font=('Consolas',12),bg='white',fg='#23364b',relief='flat',padx=15,pady=15,state='disabled'); self.stats_text.pack(fill='both',expand=True)
        self.load_config(json.loads(Path(__file__).with_name('btech_university.json').read_text())); self.after(100,self.poll)
    def load_config(self,c):
        prepare(c); self.base_config=c; self.branches.load([(b,n,json.dumps(c.get('groups',{}).get(b,{}))) for b,n in c['branches'].items()]); self.rooms.load([(r,n,c.get('room_types',{}).get(r,'classroom')) for r,n in c['rooms'].items()]); self.courses.load([(x['name'],', '.join(x['branches']),x['hours'],x.get('students',''),', '.join(map(str,x.get('student_ids',[]))),x.get('duration',1),x.get('room_type','classroom'),json.dumps(x.get('groups',{})),', '.join(x.get('allowed_rooms',[]))) for x in c['courses']]); self.days.set(', '.join(c.get('days',DAYS))); self.hours.set(', '.join(map(str,c.get('hours',HOURS)))); self.status.set('Configuration loaded. Generate to update results.')
    def load_example(self):
        self.load_config(json.loads(Path(__file__).with_name('example.json').read_text()))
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
        for name,bs,h,n,ids,dur,kind,groups,allowed in self.courses.rows():
            row=dict(name=name,branches=split(bs),hours=int(h),duration=int(dur or 1),room_type=kind or 'classroom')
            if groups: row['groups']=json.loads(groups)
            if allowed: row['allowed_rooms']=split(allowed)
            if n: row['students']=int(n)
            if ids: row['student_ids']=split(ids)
            c['courses'].append(row)
        prepare(c); return c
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
                    self.editor=ScheduleEditor(c,r['schedule']); self.result=r; self.generated_config=c; self.status.set('Generated successfully — all hard constraints passed.'); self.update_choices(); self.tabs.select(self.output); self.stats_text.configure(state='normal'); self.stats_text.delete('1.0','end'); self.stats_text.insert('end','VALIDATED SCHEDULE\n\n'+ '\n'.join(f'{k.replace("_"," ").title():25} {v}' for k,v in r['quality'].items())+f"\n\nSearch nodes: {r['nodes']}\nSuccessful attempts: {r['successful_attempts']}"); self.stats_text.configure(state='disabled')
        except queue.Empty: pass
        self.after(100,self.poll)
    def update_choices(self):
        if not self.generated_config: return
        opts=([b+' / '+g for b,n in self.generated_config['branches'].items() for g in self.generated_config.get('groups',{}).get(b,{'All':n})] if self.mode.get()=='Group' else list(self.generated_config['branches' if self.mode.get()=='Branch' else 'rooms']) if self.mode.get()!='Master' else ['All rooms']); self.choose.configure(values=opts); self.choice.set(opts[0]); self.render()
    def grid_data(self):
        c=self.generated_config; info,_,_=prepare(c); hours=sorted(set(c['hours'])|{12}); cells={(d,h):[] for d in c['days'] for h in hours}; mode=self.mode.get(); choice=self.choice.get()
        for a in self.result['schedule']:
            course=a['course']; room=a['room'];
            if mode=='Branch' and choice not in info[course]['branches']: continue
            if mode=='Group' and tuple(choice.split(' / ',1)) not in info[course]['audience']: continue
            if mode=='Classroom' and room!=choice: continue
            for h in range(a['hour'],a['hour']+info[course]['duration']): cells[a['day'],h].append((course,room))
        return c,hours,cells
    def render(self):
        if not self.result: return
        c,hours,cells=self.grid_data(); cv=self.canvas; cv.delete('all'); days=c['days']; w=max(155,(cv.winfo_width()-100)//len(days)); left=100; y=44; palette=['#dceaff','#d9f3ea','#fce8d2','#eadffd','#f8dce7','#e5edcc']; colors={x['name']:palette[i%len(palette)] for i,x in enumerate(c['courses'])}; total=sum(map(len,cells.values())); self.summary.set(f'{self.choice.get()}  |  {total} lectures  |  {sum(self.editor.remaining().values())} lectures remaining')
        for j,d in enumerate(['Time']+days):
            x=0 if j==0 else left+(j-1)*w; width=left if j==0 else w; cv.create_rectangle(x,0,x+width,44,fill='#233e60',outline='white'); cv.create_text(x+width/2,22,text=d,fill='white',font=('Segoe UI',11,'bold'))
        for h in hours:
            height= max(76, max(len(cells[d,h]) for d in days)*53+10) if h!=12 else 45
            cv.create_rectangle(0,y,left,y+height,fill='#e8eef5',outline='white'); cv.create_text(left/2,y+height/2,text=f'{h:02}:00–{14 if h==12 else h+1:02}:00',font=('Segoe UI',10),fill='#23364b')
            for j,d in enumerate(days):
                x=left+j*w; cell=cv.create_rectangle(x,y,x+w,y+height,fill='#edf0f4' if h==12 else '#f8fafc',outline='#dce3ed')
                if (d,h) in slots_for(c): cv.tag_bind(cell,'<Button-1>',lambda e,d=d,h=h:self.manual(day=d,hour=h))
                if h!=12 and (d,h) not in slots_for(c): cv.itemconfigure(cell,fill='#edf0f4'); cv.create_text(x+w/2,y+height/2,text='CLOSED',fill='#66758a')
                if h==12: cv.create_text(x+w/2,y+height/2,text='LUNCH',fill='#66758a',font=('Segoe UI',10,'bold'))
                for k,(course,room) in enumerate(cells[d,h]):
                    yy=y+5+k*53; tag=f'lecture-{j}-{h}-{k}'; idx=next(i for i,a in enumerate(self.editor.schedule) if (a['course'],a['room'],a['day'])==(course,room,d) and a['hour']<=h<a['hour']+self.editor.courses[course]['duration']); cv.create_rectangle(x+5,yy,x+w-5,yy+49,fill=colors[course],outline='',tags=(tag,)); cv.create_text(x+w/2,yy+17,text=course,width=w-16,font=('Segoe UI',10,'bold'),fill='#23364b',tags=(tag,)); cv.create_text(x+w/2,yy+38,text=room,font=('Segoe UI',9),fill='#455970',tags=(tag,)); cv.tag_bind(tag,'<Button-1>',lambda e,i=idx:self.manual(index=i))
            y+=height
        cv.configure(scrollregion=(0,0,left+w*len(days),y))
    def refresh_edit(self):
        self.result['schedule']=self.editor.schedule
        remaining=self.editor.remaining(); errors=validate(self.generated_config,self.editor.schedule)
        self.stats_text.configure(state='normal'); self.stats_text.delete('1.0','end')
        self.stats_text.insert('end',('COMPLETE — all constraints passed' if not errors else 'DRAFT — missing lectures')+'\n\n'+ '\n'.join(errors)+'\n\n'+ '\n'.join(f'{k}: {v}' for k,v in quality(self.generated_config,self.editor.schedule).items())); self.stats_text.configure(state='disabled')
        self.status.set(f'{sum(remaining.values())} lectures remaining; no conflicting placements.'); self.render()
    def install_editor(self,config,schedule):
        editor=ScheduleEditor(config,schedule); self.editor=editor; self.generated_config=config; self.result={'schedule':editor.schedule}; self.update_choices(); self.refresh_edit(); self.tabs.select(self.output)
    def blank(self):
        if self.busy: return
        if self.result and not messagebox.askyesno('Replace timetable','Start a blank timetable? Unsaved changes will be lost.'): return
        try: self.install_editor(self.config(),[])
        except Exception as e: messagebox.showerror('Configuration error',str(e))
    def undo(self):
        if not self.busy and self.editor and self.editor.undo(): self.refresh_edit()
    def save_schedule(self):
        if not self.editor: return
        p=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('JSON','*.json')]);
        if p: Path(p).write_text(json.dumps({'config':self.generated_config,'schedule':self.editor.schedule},indent=2)); self.status.set('Timetable saved.')
    def open_schedule(self):
        if self.busy: return
        p=filedialog.askopenfilename(filetypes=[('JSON','*.json')]);
        if p:
            try:
                data=json.loads(Path(p).read_text()); ScheduleEditor(data['config'],data['schedule']); self.load_config(data['config']); self.install_editor(data['config'],data['schedule'])
            except Exception as e: messagebox.showerror('Cannot open timetable',str(e))
    def manual(self,index=None,day=None,hour=None):
        if self.busy or not self.editor: return
        ed=self.editor; original=ed.schedule[index] if index is not None else None
        win=tk.Toplevel(self); win.title('Edit lecture / room availability' if original else 'Place lecture / room availability'); win.transient(self); win.grab_set(); win.geometry('850x550')
        panel=ttk.Frame(win,padding=12); panel.pack(fill='both',expand=True)
        choices=list(ed.courses); preferred=[c for c in choices if c in ed.remaining() and (self.mode.get()!='Branch' or self.choice.get() in ed.courses[c]['branches'])]
        course=tk.StringVar(value=original['course'] if original else (preferred or list(ed.remaining()) or choices)[0]); d=tk.StringVar(value=original['day'] if original else day or self.generated_config['days'][0]); h=tk.StringVar(value=str(original['hour'] if original else hour if hour is not None else self.generated_config['hours'][0])); info=tk.StringVar(); selected=tk.StringVar()
        for i,(label,var,values,width) in enumerate([('Course',course,choices,65),('Day',d,self.generated_config['days'],20),('Start hour',h,list(map(str,self.generated_config['hours'])),10)]):
            row=ttk.Frame(panel); row.pack(fill='x',pady=3); ttk.Label(row,text=label,width=12).pack(side='left'); cb=ttk.Combobox(row,textvariable=var,values=values,state='readonly',width=width); cb.pack(side='left',fill='x',expand=True)
        ttk.Label(panel,textvariable=info,wraplength=790).pack(fill='x',pady=8)
        tree=ttk.Treeview(panel,columns=('room','seats','status'),show='headings',selectmode='browse'); tree.heading('room',text='Classroom'); tree.heading('seats',text='Seats'); tree.heading('status',text='Availability / reason'); tree.column('room',width=140); tree.column('seats',width=60); tree.column('status',width=540); tree.tag_configure('free',foreground='#167044'); tree.tag_configure('blocked',foreground='#a33131'); tree.pack(fill='both',expand=True)
        bar=ttk.Frame(panel); bar.pack(fill='x',pady=8)
        def update(*args):
            tree.delete(*tree.get_children()); conflicts,rooms=ed.availability(course.get(),d.get(),int(h.get()),index); info.set(f"Enrolment: {ed.courses[course.get()]['students']} | Duration: {ed.courses[course.get()]['duration']}h | "+('Cannot place: '+ '; '.join(conflicts) if conflicts else 'Select an available classroom.')); free=[]
            for r,reasons in rooms.items():
                valid=not conflicts and not reasons; tree.insert('','end',iid=r,values=(r,self.generated_config['rooms'][r],'; '.join(reasons) if reasons else ('Course conflict' if conflicts else 'Available')),tags=('free' if valid else 'blocked',));
                if valid: free.append(r)
            if free: tree.selection_set(original['room'] if original and original['room'] in free else free[0])
        def commit():
            if not tree.selection(): return
            try: ed.place(course.get(),d.get(),int(h.get()),tree.selection()[0],index); self.refresh_edit(); win.destroy()
            except Exception as e: messagebox.showerror('Placement blocked',str(e),parent=win)
        def remove():
            if messagebox.askyesno('Delete lecture','Remove this lecture from all participating branches?',parent=win): ed.remove(index); self.refresh_edit(); win.destroy()
        ttk.Button(bar,text='Save placement',command=commit,style='Accent.TButton').pack(side='right'); ttk.Button(bar,text='Cancel',command=win.destroy).pack(side='right',padx=5)
        if original: ttk.Button(bar,text='Delete lecture',command=remove).pack(side='left')
        for var in (course,d,h): var.trace_add('write',update)
        update()
    def export(self):
        if not self.result: return
        c,hours,cells=self.grid_data(); p=filedialog.asksaveasfilename(defaultextension='.csv',filetypes=[('CSV','*.csv')]);
        if p:
            with open(p,'w',newline='',encoding='utf-8-sig') as f:
                writer=csv.writer(f); writer.writerow(['Time']+c['days']);
                for h in hours: writer.writerow([f'{h:02}:00–{14 if h==12 else h+1:02}:00']+['LUNCH' if h==12 else 'CLOSED' if (d,h) not in slots_for(c) else ' | '.join(f'{course} ({room})' for course,room in cells[d,h]) for d in c['days']])
            self.status.set('CSV exported.')

if __name__=='__main__':
    App().mainloop()
