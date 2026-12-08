"""Shared Tkinter building blocks: the base recorder form and small dialogs."""

import sqlite3
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, NamedTuple, Optional, Tuple

import student_registry as registry
from student_registry import (
    COLLEGE_PROGRAMS,
    DATABASE_FILE,
    SEMESTERS,
    YEAR_LEVELS,
    build_student_suggestions,
    format_grade,
    format_hours,
    normalize_choice,
    parse_iso_date,
    parse_school_year,
    parse_semester,
    today_iso,
)


class Field(NamedTuple):
    """Describes one form row. widget: 'entry', 'combo' (editable) or 'readonly'."""

    label: str
    key: str
    widget: str = "entry"
    values: Tuple[str, ...] = ()
    required: bool = True
    default: Any = ""  # a string, or a callable returning a string


class ValidationError(Exception):
    def __init__(self, message: str, key: Optional[str] = None,
                 title: str = "Invalid input") -> None:
        super().__init__(message)
        self.message = message
        self.key = key
        self.title = title


STUDENT_FIELDS = (
    Field("Student name", "student_name", "combo"),
    Field("Student ID", "student_id"),
    Field("Year level", "year_level", "readonly", YEAR_LEVELS),
    Field("College program", "college_program", "readonly", COLLEGE_PROGRAMS),
)

# Shared by Attendance, Grades and Stewardship so multi-term data is trackable.
METADATA_FIELDS = (
    Field("Date recorded", "date_recorded", default=today_iso),
    Field("School year", "school_year", required=False),
    Field("Semester", "semester", "readonly", ("",) + SEMESTERS, required=False),
)

SUGGESTION_DELAY_MS = 300


class BaseRecorderForm:
    """A recorder form that can be used standalone, in a Toplevel, or to edit a record.

    Subclasses set ``kind``, ``fields`` and the text attributes, and override
    ``parse_field`` (per-field validation) and optionally ``confirm``.
    """

    kind = ""
    window_title = "Recorder"
    heading = "Record"
    record_label = "Record"
    instructions = ""
    notes = ""
    saved_message = "Record saved."
    fields: Tuple[Field, ...] = ()

    def __init__(self, window: tk.Misc, record: Optional[Dict[str, Any]] = None,
                 student: Optional[Dict[str, str]] = None) -> None:
        self.window = window
        self.record = record
        self.editing = record is not None
        self.widgets: Dict[str, ttk.Entry] = {}
        self.all_fields = STUDENT_FIELDS + tuple(self.fields)
        self.selected_student_id: Optional[str] = None
        self._suggestion_after_id: Optional[str] = None

        window.title(
            "Edit {}".format(self.record_label) if self.editing else self.window_title
        )
        window.resizable(False, False)

        self.student_profiles = registry.synchronize_student_profiles()
        self.student_options = build_student_suggestions(self.student_profiles)
        self.status = tk.StringVar(
            value="" if self.editing else
            "Fill in all required fields, then select Save Record."
        )
        self._build_ui()

        if self.editing:
            self._load_record(student or {})
        else:
            self.clear_form()

    # -- layout -----------------------------------------------------------

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.window, padding=20)
        frame.grid()
        self.frame = frame
        heading = ("Edit " + self.record_label) if self.editing else self.heading
        ttk.Label(frame, text=heading, font=("Segoe UI", 16, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 4)
        )
        instructions = (
            "Update the details below. Student details can only be changed by "
            "recording under the corrected profile."
            if self.editing else self.instructions
        )
        ttk.Label(frame, text=instructions, wraplength=440).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(0, 6 if self.notes else 14)
        )
        row = 2
        if self.notes and not self.editing:
            ttk.Label(
                frame, text=self.notes, wraplength=440, foreground="#1a5fb4"
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 14))
            row += 1

        for field in self.all_fields:
            label = field.label + ("" if field.required else " (optional)")
            ttk.Label(frame, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 12), pady=5
            )
            widget = self._make_widget(frame, field)
            widget.grid(row=row, column=1, sticky="ew", pady=5)
            self.widgets[field.key] = widget
            row += 1
        self.name_entry = self.widgets["student_name"]

        buttons = ttk.Frame(frame)
        buttons.grid(row=row, column=0, columnspan=2, sticky="e", pady=(14, 8))
        if self.editing:
            ttk.Button(buttons, text="Cancel", command=self.close).grid(
                row=0, column=0, padx=(0, 8)
            )
            ttk.Button(buttons, text="Save Changes", command=self.save).grid(
                row=0, column=1
            )
        else:
            ttk.Button(buttons, text="Clear", command=self.clear_form).grid(
                row=0, column=0, padx=(0, 8)
            )
            ttk.Button(buttons, text="Close", command=self.close).grid(
                row=0, column=1, padx=(0, 8)
            )
            ttk.Button(buttons, text="Save Record", command=self.save).grid(
                row=0, column=2
            )
        row += 1
        ttk.Label(frame, textvariable=self.status).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )
        row += 1
        ttk.Label(
            frame,
            text="Data is saved in:\n{}".format(DATABASE_FILE),
            wraplength=440,
        ).grid(row=row, column=0, columnspan=2, sticky="w")

        if not self.editing:
            self.name_entry.bind("<KeyRelease>", self._filter_student_names)
            self.name_entry.bind("<<ComboboxSelected>>", self._select_student)
            self.name_entry.focus_set()
        self.window.bind("<Escape>", lambda _event: self.close())

    def _make_widget(self, parent: tk.Misc, field: Field) -> ttk.Entry:
        if field.key == "student_name":
            return ttk.Combobox(parent, width=35, values=list(self.student_options))
        if field.widget == "readonly":
            return ttk.Combobox(parent, width=35, values=field.values, state="readonly")
        if field.widget == "combo":
            return ttk.Combobox(parent, width=35, values=field.values)
        return ttk.Entry(parent, width=38)

    # -- value helpers ------------------------------------------------------

    def get_value(self, key: str) -> str:
        return self.widgets[key].get()

    def set_value(self, key: str, value: str) -> None:
        widget = self.widgets[key]
        previous_state = str(widget.cget("state"))
        widget.configure(state="normal")
        if isinstance(widget, ttk.Combobox):
            widget.set(value)
        else:
            widget.delete(0, tk.END)
            widget.insert(0, value)
        widget.configure(state=previous_state)

    def format_for_form(self, key: str, value: Any) -> str:
        if key == "grade":
            return format_grade(value)
        if key.startswith("hours_"):
            return format_hours(value)
        return "" if value is None else str(value)

    def _load_record(self, student: Dict[str, str]) -> None:
        for field in STUDENT_FIELDS:
            self.set_value(field.key, student.get(field.key, ""))
            self.widgets[field.key].configure(state="disabled")
        for field in self.fields:
            self.set_value(field.key, self.format_for_form(field.key, self.record[field.key]))
        first = self.fields[0].key if self.fields else "student_name"
        self.widgets[first].focus_set()

    def clear_form(self) -> None:
        for field in self.all_fields:
            default = field.default() if callable(field.default) else field.default
            self.set_value(field.key, default)
        self.selected_student_id = None
        self.name_entry.configure(values=list(self.student_options))
        self.name_entry.focus_set()

    # -- debounced student autocomplete ------------------------------------

    def _show_student_suggestions(self) -> None:
        self._suggestion_after_id = None
        try:
            if (self.window.focus_get() is self.name_entry
                    and self.name_entry.get().strip()):
                self.name_entry.event_generate("<Down>")
        except tk.TclError:
            pass  # window was closed while the timer was pending

    def _filter_student_names(self, event: tk.Event) -> None:
        if event.keysym in ("Down", "Up", "Return", "Escape", "Tab"):
            return
        self._cancel_suggestions()
        query = self.name_entry.get().strip().casefold()
        if self.selected_student_id is not None:
            selected = self.student_profiles.get(self.selected_student_id)
            if selected is None or query != selected["student_name"].casefold():
                for key in ("student_id", "year_level", "college_program"):
                    self.set_value(key, "")
                self.selected_student_id = None
        matches = [
            label
            for label, student in self.student_options.items()
            if query and student["student_name"].casefold().startswith(query)
        ]
        self.name_entry.configure(values=matches)
        if matches:
            self._suggestion_after_id = self.window.after(
                SUGGESTION_DELAY_MS, self._show_student_suggestions
            )

    def _select_student(self, _event: tk.Event) -> None:
        student = self.student_options.get(self.name_entry.get())
        if student is None:
            return
        self.set_value("student_name", student["student_name"])
        self.set_value("student_id", student["student_id"])
        self.set_value(
            "year_level",
            student["year_level"] if student["year_level"] in YEAR_LEVELS else "",
        )
        self.set_value(
            "college_program",
            student["college_program"]
            if student["college_program"] in COLLEGE_PROGRAMS else "",
        )
        self.selected_student_id = student["student_id"]
        self.name_entry.configure(values=list(self.student_options))

    def _cancel_suggestions(self) -> None:
        if self._suggestion_after_id is not None:
            try:
                self.window.after_cancel(self._suggestion_after_id)
            except tk.TclError:
                pass
            self._suggestion_after_id = None

    # -- validation hooks ---------------------------------------------------

    def parse_field(self, key: str, field: Field, text: str) -> Any:
        """Validate/convert one record field. Raise ValueError to reject it."""
        if key in ("date_recorded", "date"):
            return parse_iso_date(text, field.label)
        if key == "school_year":
            return parse_school_year(text)
        if key == "semester":
            return parse_semester(text)
        if field.widget == "readonly" and text:
            return normalize_choice(text, field.values, field.label)
        return text

    def validate(self, raw: Dict[str, str]) -> Dict[str, Any]:
        values = {}
        for field in self.fields:
            try:
                values[field.key] = self.parse_field(field.key, field, raw[field.key])
            except ValueError as error:
                raise ValidationError(str(error), field.key) from None
        return values

    def confirm(self, values: Dict[str, Any]) -> bool:
        """Return False to cancel the save (e.g. after asking the user)."""
        return True

    # -- saving ---------------------------------------------------------------

    def save(self) -> None:
        raw = {key: self.get_value(key).strip() for key in self.widgets}
        try:
            missing = [f for f in self.all_fields if f.required and not raw[f.key]]
            if missing:
                raise ValidationError(
                    "Please fill in: {}.".format(", ".join(f.label for f in missing)),
                    missing[0].key,
                    "Missing information",
                )
            values = self.validate(raw)
        except ValidationError as error:
            messagebox.showwarning(error.title, error.message, parent=self.window)
            if error.key in self.widgets:
                self.widgets[error.key].focus_set()
            return

        if not self.confirm(values):
            return

        try:
            if self.editing:
                registry.update_record(self.kind, self.record["id"], values)
            else:
                profile = {key: raw[key] for key in registry.PROFILE_FIELDS}
                registry.save_record(self.kind, profile, values)
        except (sqlite3.Error, OSError, ValueError) as error:
            messagebox.showerror(
                "Save failed",
                "The record could not be saved:\n{}".format(error),
                parent=self.window,
            )
            return

        if self.editing:
            self.close()
            return
        self.student_profiles = registry.load_student_profiles()
        self.student_options = build_student_suggestions(self.student_profiles)
        self.clear_form()
        self.status.set(self.saved_message)

    def close(self) -> None:
        self._cancel_suggestions()
        self.window.destroy()


# ---------------------------------------------------------------------------
# Window helpers
# ---------------------------------------------------------------------------

def open_form_window(parent: tk.Misc, form_class, record=None, student=None) -> None:
    """Open a form as a modal Toplevel and block until it is closed."""
    previous_grab = parent.grab_current()
    window = tk.Toplevel(parent)
    try:
        form_class(window, record, student)
    except (sqlite3.Error, OSError, ValueError) as error:
        window.destroy()
        messagebox.showerror(
            "Could not load student records",
            "Student records could not be read:\n{}".format(error),
            parent=parent,
        )
        return
    window.transient(parent.winfo_toplevel())
    window.wait_visibility()
    window.grab_set()
    window.focus_set()
    parent.wait_window(window)
    if previous_grab is not None:
        try:
            previous_grab.grab_set()
        except tk.TclError:
            pass


def run_standalone(form_class) -> None:
    """Run a recorder as its own application (python Attendance.py)."""
    root = tk.Tk()
    try:
        form_class(root)
    except (sqlite3.Error, OSError, ValueError) as error:
        messagebox.showerror(
            "Could not load student records",
            "Student records could not be read:\n{}".format(error),
            parent=root,
        )
        root.destroy()
        return
    root.mainloop()


def show_text_dialog(parent: tk.Misc, title: str, text: str,
                     width: int = 80, height: int = 22) -> None:
    """Modal, scrollable, read-only text window (used for import summaries)."""
    window = tk.Toplevel(parent)
    window.title(title)
    window.transient(parent.winfo_toplevel())
    frame = ttk.Frame(window, padding=14)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(0, weight=1)
    body = tk.Text(frame, width=width, height=height, wrap="word")
    scrollbar = ttk.Scrollbar(frame, orient="vertical", command=body.yview)
    body.configure(yscrollcommand=scrollbar.set)
    body.insert("1.0", text)
    body.configure(state="disabled")
    body.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")
    ttk.Button(frame, text="Close", command=window.destroy).grid(
        row=1, column=0, columnspan=2, sticky="e", pady=(10, 0)
    )
    window.wait_visibility()
    window.grab_set()
    parent.wait_window(window)
