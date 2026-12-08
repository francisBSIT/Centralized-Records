"""Central student dashboard: one window for search, recorders, CSV and CRUD."""

import csv
import importlib
import sqlite3
import tkinter as tk
from datetime import date
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional

import csv_tools
import student_registry as registry
from student_registry import format_grade, format_hours
from ui_common import open_form_window, show_text_dialog


# Recorder name -> module that provides FORM_CLASS. Importing by name lets us
# load "Non-Compliance.py" even though its file name has a hyphen.
RECORDERS = (
    ("Attendance", "Attendance"),
    ("Grades", "Grades"),
    ("Stewardship", "Stewardship"),
    ("Non-Compliance", "Non-Compliance"),
)

# kind -> (tab title, recorder module, table columns as (key, heading, width))
RECORD_VIEWS = {
    "attendance": ("Attendance", "Attendance", (
        ("date_recorded", "Date", 95), ("school_year", "School year", 90),
        ("semester", "Semester", 100), ("absences", "Absences", 75),
        ("excused_absences", "Excused", 70), ("late_arrivals", "Late", 60))),
    "grades": ("Grades", "Grades", (
        ("date_recorded", "Date", 95), ("school_year", "School year", 90),
        ("semester", "Semester", 100), ("course_code", "Course code", 100),
        ("course_title", "Course title", 220), ("grade", "Grade", 60))),
    "non_compliance": ("Non-Compliance", "Non-Compliance", (
        ("date", "Date", 95), ("violation", "Violation", 220),
        ("action_taken", "Action taken", 160), ("signed", "Signed", 60),
        ("remarks", "Remarks", 180))),
    "stewardship": ("Stewardship", "Stewardship", (
        ("date_recorded", "Date", 95), ("school_year", "School year", 90),
        ("semester", "Semester", 100), ("hours_assigned", "Assigned", 75),
        ("hours_accomplished", "Accomplished", 90),
        ("assignment", "Assignment", 220))),
}


def load_form_class(module_name: str):
    return importlib.import_module(module_name).FORM_CLASS


def cell_text(key: str, value: Any) -> str:
    if value is None:
        return ""
    if key == "grade":
        return format_grade(value)
    if key.startswith("hours_"):
        return format_hours(value)
    return str(value)


class ManageRecordsDialog:
    """Modal window to view, edit and delete one student's individual records."""

    def __init__(self, parent: tk.Misc, student: Dict[str, str]) -> None:
        self.parent = parent
        self.student = student
        self.trees: Dict[str, ttk.Treeview] = {}
        self.records: Dict[str, Dict[str, Dict[str, Any]]] = {}

        self.window = tk.Toplevel(parent)
        self.window.title("Manage Student Records")
        self.window.geometry("860x420")
        self.window.minsize(700, 340)
        self.window.transient(parent.winfo_toplevel())

        frame = ttk.Frame(self.window, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        ttk.Label(
            frame,
            text="{} ({})".format(student["student_name"], student["student_id"]),
            font=("Segoe UI", 14, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        notebook = ttk.Notebook(frame)
        notebook.grid(row=1, column=0, sticky="nsew")
        for kind, (title, _module, columns) in RECORD_VIEWS.items():
            self._build_tab(notebook, kind, title, columns)

        ttk.Label(
            frame,
            text="Double-click a row (or select it and use Edit) to change it.",
        ).grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Button(frame, text="Close", command=self.window.destroy).grid(
            row=2, column=0, sticky="e", pady=(8, 0)
        )

    def _build_tab(self, notebook, kind: str, title: str, columns) -> None:
        tab = ttk.Frame(notebook, padding=8)
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(0, weight=1)
        notebook.add(tab, text=title)

        tree = ttk.Treeview(
            tab, columns=[key for key, _h, _w in columns], show="headings", height=10
        )
        for key, heading, width in columns:
            tree.heading(key, text=heading)
            tree.column(key, width=width, minwidth=50, anchor="w")
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(tab, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)

        buttons = ttk.Frame(tab)
        buttons.grid(row=1, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(buttons, text="Edit", command=lambda: self.edit(kind)).grid(
            row=0, column=0, padx=(0, 8)
        )
        ttk.Button(buttons, text="Delete", command=lambda: self.delete(kind)).grid(
            row=0, column=1
        )
        tree.bind("<Double-1>", lambda _event: self.edit(kind))

        self.trees[kind] = tree
        self.reload(kind)

    def reload(self, kind: str) -> None:
        tree = self.trees[kind]
        columns = RECORD_VIEWS[kind][2]
        try:
            rows = registry.list_records(kind, self.student["student_id"])
        except (sqlite3.Error, OSError) as error:
            messagebox.showerror(
                "Could not load records", str(error), parent=self.window
            )
            return
        tree.delete(*tree.get_children())
        self.records[kind] = {}
        for record in rows:
            iid = str(record["id"])
            self.records[kind][iid] = record
            tree.insert(
                "", "end", iid=iid,
                values=[cell_text(key, record[key]) for key, _h, _w in columns],
            )

    def _selected(self, kind: str) -> Optional[Dict[str, Any]]:
        selection = self.trees[kind].selection()
        if not selection:
            messagebox.showinfo(
                "Select a record", "Select a record first.", parent=self.window
            )
            return None
        return self.records[kind][selection[0]]

    def edit(self, kind: str) -> None:
        record = self._selected(kind)
        if record is None:
            return
        try:
            form_class = load_form_class(RECORD_VIEWS[kind][1])
        except ImportError as error:
            messagebox.showerror("App not found", str(error), parent=self.window)
            return
        open_form_window(self.window, form_class, record=record, student=self.student)
        self.reload(kind)

    def delete(self, kind: str) -> None:
        record = self._selected(kind)
        if record is None:
            return
        if not messagebox.askyesno(
            "Delete record",
            "Permanently delete this {} record?\nThis cannot be undone.".format(
                RECORD_VIEWS[kind][0].lower()
            ),
            icon="warning",
            parent=self.window,
        ):
            return
        try:
            registry.delete_record(kind, record["id"])
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Delete failed", str(error), parent=self.window)
        self.reload(kind)

    def show(self) -> None:
        self.window.wait_visibility()
        self.window.grab_set()
        self.parent.wait_window(self.window)


class Dashboard:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.displayed: Dict[str, Dict[str, Any]] = {}
        self.selected: Optional[Dict[str, Any]] = None
        self._search_after_id: Optional[str] = None
        self._build_ui()
        self.search_students()
        root.after(200, self.offer_legacy_migration)

    # -- layout -----------------------------------------------------------

    def _build_ui(self) -> None:
        root = self.root
        root.title("Student Central Dashboard")
        root.geometry("1100x640")
        root.minsize(900, 540)

        frame = ttk.Frame(root, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(3, weight=1)

        ttk.Label(
            frame, text="Student Central Dashboard", font=("Segoe UI", 18, "bold")
        ).grid(row=0, column=0, sticky="w", pady=(0, 10))

        search_frame = ttk.Frame(frame)
        search_frame.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(search_frame, text="Search student name or ID:").grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.search_entry = ttk.Entry(search_frame, width=34)
        self.search_entry.grid(row=0, column=1, sticky="w", padx=(0, 8))
        ttk.Button(search_frame, text="Search / Refresh",
                   command=self.search_students).grid(row=0, column=2, padx=(0, 8))
        ttk.Button(search_frame, text="Manage Student Records",
                   command=self.open_manage_records).grid(row=0, column=3, padx=(0, 8))
        ttk.Button(search_frame, text="Import CSV",
                   command=self.import_csv).grid(row=0, column=4, padx=(0, 8))
        ttk.Button(search_frame, text="Export CSV",
                   command=self.export_results).grid(row=0, column=5, padx=(0, 8))
        ttk.Button(search_frame, text="Export Selected Student",
                   command=self.export_student).grid(row=0, column=6)

        # Overview panel for the selected student
        self.detail_vars = {
            key: tk.StringVar(value="")
            for key in ("name", "id", "program", "non_compliance", "stewardship",
                        "absences", "high_grades")
        }
        self.overview = ttk.LabelFrame(frame, text="Student Overview", padding=14)
        self.overview.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self.overview.columnconfigure(1, weight=1)
        detail_rows = (
            ("Name:", "name"),
            ("Student ID:", "id"),
            ("Year / Program:", "program"),
            ("Non Compliance:", "non_compliance"),
            ("Steward Hours:", "stewardship"),
            ("No. of Absences:", "absences"),
            ("Grades Above 2.5:", "high_grades"),
        )
        for row, (label, key) in enumerate(detail_rows):
            ttk.Label(self.overview, text=label, font=("Segoe UI", 11, "bold")).grid(
                row=row, column=0, sticky="nw", padx=(0, 14), pady=2
            )
            value_label = ttk.Label(
                self.overview, textvariable=self.detail_vars[key],
                font=("Segoe UI", 11), wraplength=800, justify="left",
            )
            value_label.grid(row=row, column=1, sticky="nw", pady=2)
            if key == "high_grades":
                value_label.configure(cursor="hand2")
                value_label.bind("<Button-1>", lambda _e: self.show_grade_details())
            elif key == "non_compliance":
                value_label.configure(cursor="hand2")
                value_label.bind("<Button-1>", lambda _e: self.show_violation_details())
        self.overview.grid_remove()

        # Results table (always visible)
        table_frame = ttk.Frame(frame)
        table_frame.grid(row=3, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        columns = ("student_name", "student_id", "high_grades", "absences",
                   "non_compliance", "stewardship_remaining")
        self.results = ttk.Treeview(
            table_frame, columns=columns, show="headings", height=10,
            selectmode="browse",
        )
        headings = {
            "student_name": ("Student name", 200),
            "student_id": ("Student ID", 120),
            "high_grades": ("Grades above 2.5", 130),
            "absences": ("Absences", 90),
            "non_compliance": ("Non-compliance", 120),
            "stewardship_remaining": ("Stewardship remaining", 170),
        }
        for column, (heading, width) in headings.items():
            self.results.heading(column, text=heading)
            self.results.column(column, width=width, minwidth=75, anchor="w")
        self.results.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table_frame, orient="vertical", command=self.results.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=self.results.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        self.results.configure(
            yscrollcommand=vertical.set, xscrollcommand=horizontal.set
        )

        self.status = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self.status).grid(
            row=4, column=0, sticky="w", pady=(8, 8)
        )

        navigation = ttk.Frame(frame)
        navigation.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(navigation, text="Open recorder:").pack(side="left", padx=(0, 10))
        for label, module_name in RECORDERS:
            ttk.Button(
                navigation, text=label,
                command=lambda name=module_name: self.open_recorder(name),
            ).pack(side="left", padx=(0, 8))

        self.search_entry.bind("<Return>", lambda _e: self.search_students())
        self.search_entry.bind("<KeyRelease>", self._schedule_search)
        self.results.bind("<<TreeviewSelect>>", self._on_select)
        self.results.bind("<Double-1>", self._on_double_click)
        self.search_entry.focus_set()

    # -- searching ----------------------------------------------------------

    def _schedule_search(self, event: tk.Event) -> None:
        if event.keysym == "Return":
            return
        if self._search_after_id is not None:
            self.root.after_cancel(self._search_after_id)
        self._search_after_id = self.root.after(300, self.search_students)

    def search_students(self, keep_selection: bool = True) -> None:
        if self._search_after_id is not None:
            self.root.after_cancel(self._search_after_id)
            self._search_after_id = None
        previous_id = self.selected["student_id"] if (keep_selection and self.selected) else None
        query = self.search_entry.get().strip()

        try:
            students = registry.search_students(query)
        except (sqlite3.Error, OSError) as error:
            messagebox.showerror(
                "Could not load dashboard data",
                "Student records could not be read:\n{}".format(error),
                parent=self.root,
            )
            self.status.set("Dashboard data could not be loaded.")
            return

        self.results.delete(*self.results.get_children())
        self.displayed = {}
        self.clear_details()
        chosen_iid = None
        for index, student in enumerate(students):
            iid = "student-{}".format(index)
            self.displayed[iid] = student
            self.results.insert(
                "", "end", iid=iid,
                values=(
                    student["student_name"],
                    student["student_id"],
                    student["high_grades"],
                    student["absences"],
                    student["non_compliance"],
                    format_hours(student["hours_remaining"]),
                ),
            )
            if student["student_id"] == previous_id:
                chosen_iid = iid
        if students:
            chosen_iid = chosen_iid or "student-0"
            self.results.selection_set(chosen_iid)
            self.results.see(chosen_iid)
            self.show_details(self.displayed[chosen_iid])
            if query:
                self.status.set("{} student record(s) found.".format(len(students)))
            else:
                self.status.set(
                    "Showing all {} student(s). Type a name or ID to filter.".format(
                        len(students)
                    )
                )
        elif query:
            self.status.set("No matching students found.")
        else:
            self.status.set(
                "No students yet. Use a recorder or Import CSV to add records."
            )

    # -- details panel --------------------------------------------------------

    def show_details(self, student: Dict[str, Any]) -> None:
        self.selected = student
        self.overview.grid()
        self.detail_vars["name"].set(student["student_name"])
        self.detail_vars["id"].set(student["student_id"])
        self.detail_vars["program"].set(
            "{} / {}".format(student["year_level"], student["college_program"])
        )
        self.detail_vars["non_compliance"].set(str(student["non_compliance"]))
        self.detail_vars["stewardship"].set(
            "{} remaining ({} completed of {} assigned)".format(
                format_hours(student["hours_remaining"]),
                format_hours(student["hours_accomplished"]),
                format_hours(student["hours_assigned"]),
            )
        )
        self.detail_vars["absences"].set(str(student["absences"]))
        self.detail_vars["high_grades"].set(str(student["high_grades"]))

    def clear_details(self) -> None:
        self.selected = None
        for variable in self.detail_vars.values():
            variable.set("")
        self.overview.grid_remove()

    def _on_select(self, _event: tk.Event) -> None:
        selection = self.results.selection()
        if selection and selection[0] in self.displayed:
            self.show_details(self.displayed[selection[0]])

    def _on_double_click(self, event: tk.Event) -> None:
        row = self.results.identify_row(event.y)
        if row and row in self.displayed:
            self.results.selection_set(row)
            self.show_details(self.displayed[row])
            self.open_manage_records()

    def _detail_lists(self) -> Optional[Dict[str, List[str]]]:
        if self.selected is None:
            return None
        try:
            return registry.student_details(self.selected["student_id"])
        except (sqlite3.Error, OSError) as error:
            messagebox.showerror("Could not load details", str(error), parent=self.root)
            return None

    def show_grade_details(self) -> None:
        details = self._detail_lists()
        if details is None:
            return
        messagebox.showinfo(
            "Grades above 2.5",
            "\n".join("- {}".format(g) for g in details["high_grades"])
            or "No grades above 2.5 for this student.",
            parent=self.root,
        )

    def show_violation_details(self) -> None:
        details = self._detail_lists()
        if details is None:
            return
        messagebox.showinfo(
            "Non-compliance incidents",
            "\n".join("- {}".format(v) for v in details["violations"])
            or "No non-compliance incidents for this student.",
            parent=self.root,
        )

    # -- single-window recorders and record management ------------------------

    def open_recorder(self, module_name: str) -> None:
        try:
            form_class = load_form_class(module_name)
        except ImportError as error:
            messagebox.showerror(
                "App not found",
                "Could not load {}.py:\n{}".format(module_name, error),
                parent=self.root,
            )
            return
        open_form_window(self.root, form_class)
        self.search_students()  # refresh once the recorder is closed

    def open_manage_records(self) -> None:
        if self.selected is None:
            messagebox.showinfo(
                "Select a student",
                "Select a student in the table first.",
                parent=self.root,
            )
            return
        student = registry.get_student(self.selected["student_id"])
        if student is None:
            self.search_students()
            return
        ManageRecordsDialog(self.root, student).show()
        self.search_students()

    # -- CSV import / export -----------------------------------------------

    def import_csv(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Import CSV")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        frame = ttk.Frame(dialog, padding=18)
        frame.grid()
        ttk.Label(frame, text="Import records from a CSV file",
                  font=("Segoe UI", 14, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(frame, text="Record type").grid(row=1, column=0, sticky="w", padx=(0, 12))
        type_box = ttk.Combobox(
            frame, width=28, state="readonly",
            values=[spec.label for spec in csv_tools.IMPORT_SPECS.values()],
        )
        type_box.set(csv_tools.IMPORT_SPECS["students"].label)
        type_box.grid(row=1, column=1, sticky="w", pady=4)
        columns_text = tk.StringVar()
        ttk.Label(frame, textvariable=columns_text, wraplength=460,
                  justify="left").grid(row=2, column=0, columnspan=2,
                                       sticky="w", pady=(10, 4))

        def update_columns(_event=None) -> None:
            columns_text.set(
                csv_tools.describe_import_type(csv_tools.IMPORT_LABELS[type_box.get()])
            )

        type_box.bind("<<ComboboxSelected>>", update_columns)
        update_columns()

        def choose_and_import() -> None:
            kind = csv_tools.IMPORT_LABELS[type_box.get()]
            path = filedialog.askopenfilename(
                parent=dialog,
                title="Select a CSV file to import",
                filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            )
            if not path:
                return
            try:
                result = csv_tools.import_csv(path, kind)
            except (OSError, ValueError, csv.Error, sqlite3.Error) as error:
                messagebox.showerror(
                    "Import failed",
                    "The file could not be imported:\n{}".format(error),
                    parent=dialog,
                )
                return
            dialog.destroy()
            show_text_dialog(self.root, "Import summary", result.summary())

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).grid(
            row=0, column=0, padx=(0, 8))
        ttk.Button(buttons, text="Choose File and Import...",
                   command=choose_and_import).grid(row=0, column=1)

        dialog.wait_visibility()
        dialog.grab_set()
        self.root.wait_window(dialog)
        self.search_students()

    def export_results(self) -> None:
        students = [self.displayed[iid] for iid in self.results.get_children()
                    if iid in self.displayed]
        if not students:
            messagebox.showinfo("Nothing to export",
                                "There are no results to export.", parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export dashboard results",
            defaultextension=".csv",
            initialfile="student_dashboard_{}.csv".format(date.today().isoformat()),
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            count = csv_tools.export_dashboard_csv(path, students)
        except OSError as error:
            messagebox.showerror("Export failed", str(error), parent=self.root)
            return
        messagebox.showinfo("Export complete",
                            "Exported {} student(s) to:\n{}".format(count, path),
                            parent=self.root)

    def export_student(self) -> None:
        if self.selected is None:
            messagebox.showinfo("Select a student",
                                "Select a student in the table first.", parent=self.root)
            return
        student_id = self.selected["student_id"]
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Export student summary",
            defaultextension=".csv",
            initialfile="student_{}_{}.csv".format(student_id, date.today().isoformat()),
            filetypes=[("CSV files", "*.csv")],
        )
        if not path:
            return
        try:
            csv_tools.export_student_report(path, student_id)
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Export failed", str(error), parent=self.root)
            return
        messagebox.showinfo("Export complete", "Saved to:\n{}".format(path),
                            parent=self.root)

    # -- one-time legacy migration --------------------------------------------

    def offer_legacy_migration(self) -> None:
        try:
            if registry.get_meta("legacy_csv_migration"):
                return
            legacy = csv_tools.find_legacy_files(registry.DATA_DIRECTORY)
            if not legacy:
                return
            names = "\n".join("  - {}".format(path.name) for path, _kind in legacy)
            if not messagebox.askyesno(
                "Import existing CSV data?",
                "Old CSV record files were found:\n{}\n\nImport them into the new "
                "database now? The original files will not be changed or deleted."
                .format(names),
                parent=self.root,
            ):
                registry.set_meta("legacy_csv_migration", "declined")
                return
            summary = csv_tools.migrate_legacy_csvs(registry.DATA_DIRECTORY)
            registry.set_meta("legacy_csv_migration", "done")
        except (sqlite3.Error, OSError) as error:
            messagebox.showerror("Migration failed", str(error), parent=self.root)
            return
        self.search_students()
        show_text_dialog(self.root, "Legacy CSV import summary", summary)


def main() -> None:
    root = tk.Tk()
    try:
        registry.initialize_database()
    except (sqlite3.Error, OSError) as error:
        messagebox.showerror(
            "Database error",
            "The student database could not be opened:\n{}".format(error),
            parent=root,
        )
        root.destroy()
        return
    Dashboard(root)
    root.mainloop()


if __name__ == "__main__":
    main()
