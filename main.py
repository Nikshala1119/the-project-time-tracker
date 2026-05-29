#!/usr/bin/env python3
import sys, json, csv, platform, subprocess
from datetime import datetime
from pathlib import Path
from PyQt6.QtWidgets import *
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from sqlalchemy import create_engine, Column, Integer, String, Text, ForeignKey, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# ── Models ────────────────────────────────────────────────────────────────────
class Base(DeclarativeBase): pass
class Project(Base):
    __tablename__ = "projects"
    id = Column(Integer, primary_key=True); name = Column(String, unique=True, nullable=False)
    color = Column(String, default="#4A90E2"); client = Column(String, default=""); archived = Column(Integer, default=0)
class Tag(Base):
    __tablename__ = "tags"
    id = Column(Integer, primary_key=True); name = Column(String, unique=True, nullable=False); color = Column(String, default="#7C3AED")
class TimeEntry(Base):
    __tablename__ = "time_entries"
    id = Column(Integer, primary_key=True); project_id = Column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    description = Column(Text, default=""); start_time = Column(String, nullable=False); end_time = Column(String)
    duration = Column(Integer, default=0); is_running = Column(Integer, default=0); window_log = Column(Text, default="[]")
class EntryTag(Base):
    __tablename__ = "entry_tags"
    entry_id = Column(Integer, ForeignKey("time_entries.id", ondelete="CASCADE"), primary_key=True)
    tag_id = Column(Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)
class Setting(Base):
    __tablename__ = "settings"; key = Column(String, primary_key=True); value = Column(String)

DB_PATH = Path.home() / ".time-tracker" / "tracker.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})
@event.listens_for(engine, "connect")
def _fk(c, _): c.execute("PRAGMA foreign_keys=ON")
Base.metadata.create_all(engine)
Sess = sessionmaker(bind=engine)
def S(): return Sess()

# ── Utilities ─────────────────────────────────────────────────────────────────
def hms(s): return f"{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}"
def now_iso(): return datetime.now().isoformat()
def active_window():
    try:
        if platform.system() == "Windows":
            import ctypes; b = ctypes.create_unicode_buffer(512)
            ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), b, 512); return b.value
        if platform.system() == "Darwin":
            return subprocess.check_output(["osascript", "-e", 'tell app "System Events" to get name of first process whose frontmost is true'], text=True).strip()
        return subprocess.check_output(["xdotool", "getactivewindow", "getwindowname"], text=True).strip()
    except: return ""

# ── DB helpers ────────────────────────────────────────────────────────────────
def _proj_dict(p): return {"id": p.id, "name": p.name, "color": p.color, "client": p.client}
def _tag_dict(t): return {"id": t.id, "name": t.name, "color": t.color}
def _entry_dict(e): return {"id": e.id, "project_id": e.project_id, "description": e.description,
    "start_time": e.start_time, "end_time": e.end_time, "duration": e.duration, "is_running": e.is_running}

def get_projects(all_=False):
    with S() as s:
        q = s.query(Project) if all_ else s.query(Project).filter(Project.archived == 0)
        return [_proj_dict(p) for p in q.order_by(Project.name)]
def get_tags():
    with S() as s: return [_tag_dict(t) for t in s.query(Tag).order_by(Tag.name)]
def get_entries(start=None, end=None, pid=None, search=None):
    with S() as s:
        q = s.query(TimeEntry)
        if start: q = q.filter(TimeEntry.start_time >= start)
        if end: q = q.filter(TimeEntry.start_time <= end + "T23:59:59")
        if pid: q = q.filter(TimeEntry.project_id == pid)
        if search: q = q.filter(TimeEntry.description.ilike(f"%{search}%"))
        return [_entry_dict(e) for e in q.order_by(TimeEntry.start_time.desc())]
def get_running():
    with S() as s:
        e = s.query(TimeEntry).filter(TimeEntry.is_running == 1).first()
        return _entry_dict(e) if e else None
def create_project(name, color="#4A90E2", client=""):
    with S() as s:
        p = Project(name=name, color=color, client=client); s.add(p); s.flush(); pid = p.id; s.commit(); return pid
def create_tag(name, color="#7C3AED"):
    with S() as s:
        t = Tag(name=name, color=color); s.add(t); s.flush(); tid = t.id; s.commit(); return tid
def create_entry(start, pid=None, desc="", tag_ids=None):
    with S() as s:
        e = TimeEntry(project_id=pid, description=desc, start_time=start, is_running=1)
        s.add(e); s.flush()
        for tid in (tag_ids or []): s.add(EntryTag(entry_id=e.id, tag_id=tid))
        s.commit(); return e.id
def update_entry(eid, **kw):
    with S() as s:
        e = s.get(TimeEntry, eid)
        if e: [setattr(e, k, v) for k, v in kw.items()]; s.commit()
def stop_entry(eid, dur, end):
    update_entry(eid, duration=dur, end_time=end, is_running=0)
def delete_entry(eid):
    with S() as s:
        e = s.get(TimeEntry, eid)
        if e: s.delete(e); s.commit()
def delete_project(pid):
    with S() as s:
        p = s.get(Project, pid)
        if p: s.delete(p); s.commit()
def delete_tag(tid):
    with S() as s:
        t = s.get(Tag, tid)
        if t: s.delete(t); s.commit()
def edit_project(pid, name, color, client):
    with S() as s:
        p = s.get(Project, pid)
        if p: p.name = name; p.color = color; p.client = client; s.commit()
def edit_tag(tid, name, color):
    with S() as s:
        t = s.get(Tag, tid)
        if t: t.name = name; t.color = color; s.commit()
def append_window(eid, win):
    with S() as s:
        e = s.get(TimeEntry, eid)
        if not e: return
        log = json.loads(e.window_log or "[]"); log.append({"time": now_iso(), "window": win})
        e.window_log = json.dumps(log); s.commit()
def get_setting(k, d=None):
    with S() as s: r = s.get(Setting, k); return r.value if r else d
def set_setting(k, v):
    with S() as s: s.merge(Setting(key=k, value=str(v))); s.commit()

# ── Export ────────────────────────────────────────────────────────────────────
def export_csv(entries, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["Date", "Start", "End", "Duration", "Project", "Description"])
        for e in entries:
            s = e["start_time"][:19].replace("T", " "); en = (e["end_time"] or "")[:19].replace("T", " ")
            w.writerow([s[:10], s, en, hms(e["duration"] or 0), e.get("project_name", ""), e["description"]])
def export_pdf(entries, path):
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
        from reportlab.lib import colors; from reportlab.lib.styles import getSampleStyleSheet
        doc = SimpleDocTemplate(path, pagesize=A4); styles = getSampleStyleSheet()
        data = [["Date","Start","End","Duration","Project","Description"]]
        for e in entries:
            s = e["start_time"][:19].replace("T"," "); en = (e["end_time"] or "")[:19].replace("T"," ")
            data.append([s[:10], s[11:], en[11:], hms(e["duration"] or 0), e.get("project_name",""), e["description"]])
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#4A90E2")),("TEXTCOLOR",(0,0),(-1,0),colors.white),
            ("GRID",(0,0),(-1,-1),0.5,colors.grey),("FONTSIZE",(0,0),(-1,-1),8),
            ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#f5f5f5")])]))
        doc.build([Paragraph("Time Tracker Report", styles["h1"]), t])
    except ImportError: QMessageBox.warning(None, "PDF", "Install reportlab: pip install reportlab")

# ── Idle detection (optional pynput) ─────────────────────────────────────────
_last_input = [datetime.now()]
try:
    from pynput import keyboard, mouse
    def _on_input(*_): _last_input[0] = datetime.now()
    keyboard.Listener(on_press=_on_input, daemon=True).start()
    mouse.Listener(on_move=_on_input, on_click=_on_input, daemon=True).start()
    IDLE_OK = True
except Exception: IDLE_OK = False

# ── Timer Tab ─────────────────────────────────────────────────────────────────
class TimerTab(QWidget):
    def __init__(self):
        super().__init__(); self._elapsed = 0; self._eid = None; self._running = False; self._paused = False
        lay = QVBoxLayout(self)
        self.clock = QLabel("00:00:00", alignment=Qt.AlignmentFlag.AlignCenter)
        self.clock.setStyleSheet("font-size:64px;font-weight:bold;font-family:monospace;"); lay.addWidget(self.clock)
        self.desc = QLineEdit(placeholderText="What are you working on?"); lay.addWidget(self.desc)
        row = QHBoxLayout(); self.proj = QComboBox()
        row.addWidget(QLabel("Project:")); row.addWidget(self.proj); lay.addLayout(row)
        btns = QHBoxLayout()
        self.btn_start = QPushButton("▶ Start"); self.btn_start.clicked.connect(self.toggle)
        self.btn_stop = QPushButton("■ Stop"); self.btn_stop.clicked.connect(self.stop); self.btn_stop.setEnabled(False)
        btns.addWidget(self.btn_start); btns.addWidget(self.btn_stop); lay.addLayout(btns)
        self.win_lbl = QLabel("Active window: —"); self.win_lbl.setStyleSheet("color:gray;font-size:11px;"); lay.addWidget(self.win_lbl)
        lay.addStretch()
        self._tick = QTimer(interval=1000); self._tick.timeout.connect(self._on_tick)
        self._win_t = QTimer(interval=10000); self._win_t.timeout.connect(lambda: self._eid and append_window(self._eid, active_window()))
        self._idle_t = QTimer(interval=30000); self._idle_t.timeout.connect(self._check_idle)
        r = get_running()
        if r:
            self._eid = r["id"]; self._elapsed = int((datetime.now() - datetime.fromisoformat(r["start_time"])).total_seconds())
            self._running = True; self._tick.start(); self._win_t.start(); self._idle_t.start()
            self.btn_start.setText("⏸ Pause"); self.btn_stop.setEnabled(True)
        self.refresh()
    def refresh(self):
        self.proj.clear(); self.proj.addItem("No Project", None)
        for p in get_projects(): self.proj.addItem(p["name"], p["id"])
    def toggle(self):
        if not self._running:
            self._eid = create_entry(now_iso(), pid=self.proj.currentData(), desc=self.desc.text())
            self._elapsed = 0; self._running = True; self._paused = False
            self._tick.start(); self._win_t.start(); self._idle_t.start()
            self.btn_start.setText("⏸ Pause"); self.btn_stop.setEnabled(True)
        elif not self._paused:
            self._paused = True; self._tick.stop(); self.btn_start.setText("▶ Resume")
        else:
            self._paused = False; self._tick.start(); self.btn_start.setText("⏸ Pause")
    def stop(self):
        if not self._running: return
        self._tick.stop(); self._win_t.stop(); self._idle_t.stop()
        stop_entry(self._eid, self._elapsed, now_iso())
        self._running = False; self._paused = False; self._elapsed = 0; self._eid = None
        self.clock.setText("00:00:00"); self.btn_start.setText("▶ Start"); self.btn_stop.setEnabled(False)
    def _on_tick(self):
        self._elapsed += 1; self.clock.setText(hms(self._elapsed))
        self.win_lbl.setText(f"Active window: {active_window() or '—'}")
    def _check_idle(self):
        if not IDLE_OK or not self._running: return
        idle_secs = (datetime.now() - _last_input[0]).total_seconds()
        thresh = int(get_setting("idle_minutes", "5")) * 60
        if idle_secs >= thresh:
            mins = int(idle_secs // 60)
            r = QMessageBox.question(self, "Idle Detected", f"Idle for {mins} min. Discard idle time?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r == QMessageBox.StandardButton.Yes: self._elapsed = max(0, self._elapsed - int(idle_secs))
            _last_input[0] = datetime.now()
    def elapsed(self): return self._elapsed
    def is_running(self): return self._running

# ── Entries Tab ───────────────────────────────────────────────────────────────
class EntriesTab(QWidget):
    def __init__(self):
        super().__init__(); lay = QVBoxLayout(self)
        bar = QHBoxLayout(); self.search = QLineEdit(placeholderText="Search…"); self.search.textChanged.connect(self.refresh)
        self.pf = QComboBox(); self.pf.currentIndexChanged.connect(self.refresh)
        self.df = QDateEdit(QDate.currentDate().addDays(-30), calendarPopup=True); self.df.dateChanged.connect(self.refresh)
        self.dt = QDateEdit(QDate.currentDate(), calendarPopup=True); self.dt.dateChanged.connect(self.refresh)
        add = QPushButton("+ Add"); add.clicked.connect(lambda: self._dlg(None))
        for w in [self.search, QLabel("Project:"), self.pf, QLabel("From:"), self.df, QLabel("To:"), self.dt, add]: bar.addWidget(w)
        lay.addLayout(bar)
        self.tbl = QTableWidget(0, 6, editTriggers=QTableWidget.EditTrigger.NoEditTriggers,
            selectionBehavior=QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.setHorizontalHeaderLabels(["Date","Time","Duration","Project","Description",""])
        self.tbl.horizontalHeader().setStretchLastSection(True); lay.addWidget(self.tbl); self.refresh()
    def refresh(self):
        self.pf.blockSignals(True); cur = self.pf.currentData(); self.pf.clear(); self.pf.addItem("All", None)
        for p in get_projects(): self.pf.addItem(p["name"], p["id"])
        idx = self.pf.findData(cur);
        if idx >= 0: self.pf.setCurrentIndex(idx)
        self.pf.blockSignals(False)
        entries = get_entries(self.df.date().toString("yyyy-MM-dd"), self.dt.date().toString("yyyy-MM-dd"),
                              self.pf.currentData(), self.search.text() or None)
        projs = {p["id"]: p["name"] for p in get_projects(all_=True)}
        self.tbl.setRowCount(len(entries))
        for i, e in enumerate(entries):
            s = e["start_time"][:19].replace("T"," "); en = (e["end_time"] or "—")[:19].replace("T"," ")
            for j, v in enumerate([s[:10], f"{s[11:]}–{en[11:]}", hms(e["duration"] or 0), projs.get(e["project_id"],"—"), e["description"]]):
                self.tbl.setItem(i, j, QTableWidgetItem(v))
            cell = QWidget(); r = QHBoxLayout(cell); r.setContentsMargins(2,2,2,2)
            eb = QPushButton("Edit"); eb.clicked.connect(lambda _, eid=e["id"]: self._dlg(eid))
            db_ = QPushButton("Del"); db_.clicked.connect(lambda _, eid=e["id"]: self._del(eid))
            r.addWidget(eb); r.addWidget(db_); self.tbl.setCellWidget(i, 5, cell)
        self.tbl.resizeColumnsToContents()
    def _dlg(self, eid):
        if EntryDialog(eid, self).exec(): self.refresh()
    def _del(self, eid):
        if QMessageBox.question(self,"Delete","Delete entry?") == QMessageBox.StandardButton.Yes: delete_entry(eid); self.refresh()

# ── Reports Tab ───────────────────────────────────────────────────────────────
class ReportsTab(QWidget):
    def __init__(self):
        super().__init__(); self._data = []; lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.df = QDateEdit(QDate.currentDate().addDays(-30), calendarPopup=True)
        self.dt = QDateEdit(QDate.currentDate(), calendarPopup=True)
        gen = QPushButton("Generate"); gen.clicked.connect(self.generate)
        ec = QPushButton("CSV"); ec.clicked.connect(self._csv)
        ep = QPushButton("PDF"); ep.clicked.connect(self._pdf)
        for w in [QLabel("From:"),self.df,QLabel("To:"),self.dt,gen,ec,ep]: bar.addWidget(w)
        bar.addStretch(); lay.addLayout(bar)
        self.summary = QLabel(); lay.addWidget(self.summary)
        self.tbl = QTableWidget(0, 3, editTriggers=QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setHorizontalHeaderLabels(["Project","Entries","Total Time"]); lay.addWidget(self.tbl)
        self.generate()
    def generate(self):
        projs = {p["id"]: p["name"] for p in get_projects(all_=True)}
        self._data = get_entries(self.df.date().toString("yyyy-MM-dd"), self.dt.date().toString("yyyy-MM-dd"))
        for e in self._data: e["project_name"] = projs.get(e["project_id"], "—")
        total = sum(e["duration"] or 0 for e in self._data)
        self.summary.setText(f"Total: {hms(total)}  |  Entries: {len(self._data)}")
        agg = {}
        for e in self._data:
            k = e["project_name"]; agg[k] = agg.get(k, [0,0]); agg[k][0] += 1; agg[k][1] += e["duration"] or 0
        rows = sorted(agg.items(), key=lambda x: -x[1][1]); self.tbl.setRowCount(len(rows))
        for i,(n,(cnt,dur)) in enumerate(rows):
            for j,v in enumerate([n,str(cnt),hms(dur)]): self.tbl.setItem(i,j,QTableWidgetItem(v))
        self.tbl.resizeColumnsToContents()
    def _csv(self):
        p,_ = QFileDialog.getSaveFileName(self,"Save CSV","report.csv","CSV (*.csv)")
        if p: self.generate(); export_csv(self._data, p)
    def _pdf(self):
        p,_ = QFileDialog.getSaveFileName(self,"Save PDF","report.pdf","PDF (*.pdf)")
        if p: self.generate(); export_pdf(self._data, p)

# ── Projects & Tags Tab ───────────────────────────────────────────────────────
class ProjectsTab(QWidget):
    def __init__(self):
        super().__init__(); lay = QHBoxLayout(self)
        for title, is_proj in [("Projects", True), ("Tags", False)]:
            col = QVBoxLayout(); col.addWidget(QLabel(f"<b>{title}</b>"))
            lst = QListWidget(); lst.itemDoubleClicked.connect(lambda item, ip=is_proj: self._edit(item, ip))
            add = QPushButton(f"+ New {title[:-1]}"); add.clicked.connect(lambda _, ip=is_proj: self._add(ip))
            dlt = QPushButton("Delete Selected"); dlt.clicked.connect(lambda _, l=lst, ip=is_proj: self._del(l, ip))
            col.addWidget(add); col.addWidget(lst); col.addWidget(dlt); lay.addLayout(col)
            if is_proj: self.plst = lst
            else: self.tlst = lst
        self.refresh()
    def refresh(self):
        self.plst.clear()
        for p in get_projects():
            it = QListWidgetItem(f"{p['name']}" + (f" [{p['client']}]" if p["client"] else ""))
            it.setData(Qt.ItemDataRole.UserRole, p); it.setForeground(QColor(p["color"])); self.plst.addItem(it)
        self.tlst.clear()
        for t in get_tags():
            it = QListWidgetItem(t["name"]); it.setData(Qt.ItemDataRole.UserRole, t)
            it.setForeground(QColor(t["color"])); self.tlst.addItem(it)
    def _add(self, is_proj):
        name, ok = QInputDialog.getText(self, "New", "Name:")
        if ok and name:
            color = QColorDialog.getColor(QColor("#4A90E2" if is_proj else "#7C3AED"), self, "Pick Color")
            if is_proj: client, ok2 = QInputDialog.getText(self, "Client", "Client (optional):")
            else: client, ok2 = "", True
            if ok2:
                (create_project if is_proj else create_tag)(name, color.name(), *([client] if is_proj else []))
                self.refresh()
    def _edit(self, item, is_proj):
        d = item.data(Qt.ItemDataRole.UserRole)
        name, ok = QInputDialog.getText(self, "Edit", "Name:", text=d["name"])
        if not ok: return
        color = QColorDialog.getColor(QColor(d["color"]), self, "Pick Color")
        if is_proj:
            client, ok2 = QInputDialog.getText(self, "Client", "Client:", text=d.get("client",""))
            if ok2: edit_project(d["id"], name, color.name(), client)
        else: edit_tag(d["id"], name, color.name())
        self.refresh()
    def _del(self, lst, is_proj):
        item = lst.currentItem()
        if item and QMessageBox.question(self,"Delete","Delete?") == QMessageBox.StandardButton.Yes:
            (delete_project if is_proj else delete_tag)(item.data(Qt.ItemDataRole.UserRole)["id"]); self.refresh()

# ── Entry Dialog ──────────────────────────────────────────────────────────────
class EntryDialog(QDialog):
    def __init__(self, eid, parent=None):
        super().__init__(parent); self.eid = eid; self.setWindowTitle("Edit Entry" if eid else "Add Entry"); self.setMinimumWidth(380)
        lay = QFormLayout(self)
        self.desc = QLineEdit(); self.proj = QComboBox(); self.proj.addItem("No Project", None)
        for p in get_projects(): self.proj.addItem(p["name"], p["id"])
        self.start = QDateTimeEdit(calendarPopup=True); self.end = QDateTimeEdit(calendarPopup=True)
        lay.addRow("Description:", self.desc); lay.addRow("Project:", self.proj)
        lay.addRow("Start:", self.start); lay.addRow("End:", self.end)
        if eid:
            with S() as s:
                e = s.get(TimeEntry, eid)
                if e:
                    self.desc.setText(e.description or ""); idx = self.proj.findData(e.project_id)
                    if idx >= 0: self.proj.setCurrentIndex(idx)
                    self.start.setDateTime(QDateTime.fromString(e.start_time[:19], "yyyy-MM-ddThh:mm:ss"))
                    self.end.setDateTime(QDateTime.fromString((e.end_time or e.start_time)[:19], "yyyy-MM-ddThh:mm:ss"))
        else:
            n = QDateTime.currentDateTime(); self.start.setDateTime(n); self.end.setDateTime(n)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self._save); btns.rejected.connect(self.reject); lay.addRow(btns)
    def _save(self):
        s = self.start.dateTime().toString("yyyy-MM-ddThh:mm:ss"); e = self.end.dateTime().toString("yyyy-MM-ddThh:mm:ss")
        dur = max(0, self.start.dateTime().secsTo(self.end.dateTime()))
        if self.eid: update_entry(self.eid, description=self.desc.text(), project_id=self.proj.currentData(), start_time=s, end_time=e, duration=dur)
        else: eid = create_entry(s, pid=self.proj.currentData(), desc=self.desc.text()); stop_entry(eid, dur, e)
        self.accept()

# ── Main Window ───────────────────────────────────────────────────────────────
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle("Time Tracker"); self.setMinimumSize(900, 600)
        tabs = QTabWidget()
        self.tt = TimerTab(); self.et = EntriesTab(); self.rt = ReportsTab(); self.pt = ProjectsTab()
        tabs.addTab(self.tt, "⏱ Timer"); tabs.addTab(self.et, "📋 Entries")
        tabs.addTab(self.rt, "📊 Reports"); tabs.addTab(self.pt, "🗂 Projects & Tags")
        tabs.currentChanged.connect(lambda i: [self.et.refresh(), self.tt.refresh()][0] if i==1 else
                                               [self.rt.generate(), self.tt.refresh()][0] if i==2 else
                                               self.pt.refresh() if i==3 else self.tt.refresh())
        self.setCentralWidget(tabs)
        self._sl = QLabel("Ready"); self.statusBar().addWidget(self._sl)
        t = QTimer(self, interval=1000); t.timeout.connect(lambda: self._sl.setText(
            f"Timer: {hms(self.tt.elapsed())}" if self.tt.is_running() else "Ready")); t.start()

if __name__ == "__main__":
    app = QApplication(sys.argv); app.setApplicationName("Time Tracker")
    w = MainWindow(); w.show(); sys.exit(app.exec())
