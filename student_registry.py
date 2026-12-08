"""Shared SQLite storage, validation helpers and student profile access.

Every recorder app and the central dashboard use this module, so all data
lives in one local database file (``student_system.db``) that is created
automatically on first use.
"""

import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


DATA_DIRECTORY = Path(__file__).resolve().parent
DATABASE_FILE = DATA_DIRECTORY / "student_system.db"

YEAR_LEVELS = ("1st year", "2nd year", "3rd year", "4th year")
COLLEGE_PROGRAMS = ("BSIT", "BSAIS", "BEED", "BSPsy", "BSE-ENG", "BSE-SCI", "BSE-MATH")
SEMESTERS = ("1st semester", "2nd semester", "Summer")
GRADE_OPTIONS = (
    "1.0",
    "1.25",
    "1.5",
    "1.75",
    "2.0",
    "2.25",
    "2.5",
    "2.75",
    "3.0",
    "4.0",
    "5.0",
)
SIGNED_OPTIONS = ("Yes", "No")
GRADE_ALERT_THRESHOLD = 2.5

PROFILE_FIELDS = ("student_id", "student_name", "year_level", "college_program")

# Columns (besides id / student_id) stored for each record type. The record
# type name is also the table name, so these lists double as a SQL whitelist.
RECORD_COLUMNS = {
    "attendance": (
        "date_recorded",
        "school_year",
        "semester",
        "absences",
        "excused_absences",
        "late_arrivals",
    ),
    "grades": (
        "date_recorded",
        "school_year",
        "semester",
        "course_code",
        "course_title",
        "grade",
    ),
    "non_compliance": (
        "date",
        "violation",
        "action_taken",
        "signed",
        "remarks",
    ),
    "stewardship": (
        "date_recorded",
        "school_year",
        "semester",
        "hours_assigned",
        "hours_accomplished",
        "assignment",
    ),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS students (
    student_id      TEXT PRIMARY KEY,
    student_name    TEXT NOT NULL,
    year_level      TEXT NOT NULL,
    college_program TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attendance (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id       TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE CASCADE ON UPDATE CASCADE,
    date_recorded    TEXT NOT NULL DEFAULT (date('now', 'localtime')),
    school_year      TEXT NOT NULL DEFAULT '',
    semester         TEXT NOT NULL DEFAULT '',
    absences         INTEGER NOT NULL CHECK (absences >= 0),
    excused_absences INTEGER NOT NULL CHECK (excused_absences >= 0),
    late_arrivals    INTEGER NOT NULL CHECK (late_arrivals >= 0)
);

CREATE TABLE IF NOT EXISTS grades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id    TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE CASCADE ON UPDATE CASCADE,
    date_recorded TEXT NOT NULL DEFAULT (date('now', 'localtime')),
    school_year   TEXT NOT NULL DEFAULT '',
    semester      TEXT NOT NULL DEFAULT '',
    course_code   TEXT NOT NULL,
    course_title  TEXT NOT NULL,
    grade         REAL NOT NULL CHECK (grade >= 1.0 AND grade <= 5.0)
);

CREATE TABLE IF NOT EXISTS non_compliance (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id   TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE CASCADE ON UPDATE CASCADE,
    date         TEXT NOT NULL,
    violation    TEXT NOT NULL,
    action_taken TEXT NOT NULL,
    signed       TEXT NOT NULL CHECK (signed IN ('Yes', 'No')),
    remarks      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS stewardship (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id         TEXT NOT NULL
        REFERENCES students(student_id) ON DELETE CASCADE ON UPDATE CASCADE,
    date_recorded      TEXT NOT NULL DEFAULT (date('now', 'localtime')),
    school_year        TEXT NOT NULL DEFAULT '',
    semester           TEXT NOT NULL DEFAULT '',
    hours_assigned     REAL NOT NULL CHECK (hours_assigned >= 0),
    hours_accomplished REAL NOT NULL CHECK (hours_accomplished >= 0),
    assignment         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attendance_student ON attendance(student_id);
CREATE INDEX IF NOT EXISTS idx_grades_student ON grades(student_id);
CREATE INDEX IF NOT EXISTS idx_non_compliance_student ON non_compliance(student_id);
CREATE INDEX IF NOT EXISTS idx_stewardship_student ON stewardship(student_id);
"""

_schema_ready_for: Optional[str] = None


# ---------------------------------------------------------------------------
# Connection handling
# ---------------------------------------------------------------------------

def connect() -> sqlite3.Connection:
    """Open the database, creating the file and tables if needed."""
    global _schema_ready_for
    connection = sqlite3.connect(str(DATABASE_FILE))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    # SQLite's built-in lower() only handles ASCII; casefold() handles names
    # such as "Ñ" correctly.
    connection.create_function(
        "casefold", 1, lambda text: (text or "").casefold()
    )
    if _schema_ready_for != str(DATABASE_FILE):
        connection.executescript(SCHEMA)
        _schema_ready_for = str(DATABASE_FILE)
    return connection


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    """Yield a connection; commit on success, roll back on any error."""
    connection = connect()
    try:
        yield connection
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> bool:
    """Create the database and tables if missing. Returns True if newly created."""
    created = not DATABASE_FILE.exists()
    with database():
        pass
    return created


def get_meta(key: str) -> Optional[str]:
    with database() as connection:
        row = connection.execute(
            "SELECT value FROM meta WHERE key = ?", (key,)
        ).fetchone()
    return row["value"] if row else None


def set_meta(key: str, value: str) -> None:
    with database() as connection:
        connection.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
            if sqlite3.sqlite_version_info >= (3, 24, 0)
            else "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            (key, value),
        )


# ---------------------------------------------------------------------------
# Validation and formatting helpers (used by forms and the CSV importer)
# ---------------------------------------------------------------------------

def today_iso() -> str:
    return date.today().isoformat()


def parse_count(value: str, label: str) -> int:
    try:
        count = int(value)
    except (ValueError, TypeError):
        raise ValueError("{} must be a whole number.".format(label)) from None
    if count < 0:
        raise ValueError("{} cannot be negative.".format(label))
    return count


def parse_hours(value: str, label: str) -> float:
    try:
        hours = Decimal(value)
    except (InvalidOperation, TypeError):
        raise ValueError("{} must be a number.".format(label)) from None
    if not hours.is_finite() or hours < 0:
        raise ValueError("{} must be zero or greater.".format(label))
    return float(hours)


def parse_grade(value: str) -> float:
    try:
        grade = Decimal(value)
    except (InvalidOperation, TypeError):
        raise ValueError(
            "Grade must be one of: {}.".format(", ".join(GRADE_OPTIONS))
        ) from None
    if grade not in {Decimal(option) for option in GRADE_OPTIONS}:
        raise ValueError(
            "Grade {!r} is not on the grade scale ({}).".format(
                value, ", ".join(GRADE_OPTIONS)
            )
        )
    return float(grade)


def parse_iso_date(value: str, label: str = "Date") -> str:
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (ValueError, TypeError):
        pass
    raise ValueError(
        "{} must be a valid date in YYYY-MM-DD format (for example, 2026-12-08).".format(
            label
        )
    )


def parse_school_year(value: str) -> str:
    """Optional. Accepts blank or a range like 2026-2027."""
    if not value:
        return ""
    match = re.fullmatch(r"(\d{4})-(\d{4})", value)
    if not match or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError(
            "School year must look like 2026-2027 (consecutive years) or be left blank."
        )
    return value


def normalize_choice(value: str, options, label: str) -> str:
    """Match value to one of options ignoring case; return the canonical option."""
    for option in options:
        if value.casefold() == option.casefold():
            return option
    raise ValueError(
        "{} must be one of: {}.".format(label, ", ".join(o for o in options if o))
    )


def parse_semester(value: str) -> str:
    """Optional. Blank or one of SEMESTERS."""
    if not value:
        return ""
    return normalize_choice(value, SEMESTERS, "Semester")


def format_grade(grade: float) -> str:
    text = "{:.2f}".format(grade).rstrip("0")
    return text + "0" if text.endswith(".") else text


def format_hours(hours: float) -> str:
    return format(Decimal(str(round(hours, 4))).normalize(), "f")


# ---------------------------------------------------------------------------
# Student profiles
# ---------------------------------------------------------------------------

def clean_profile(profile: Dict[str, str]) -> Dict[str, str]:
    cleaned = {
        field: (profile.get(field) or "").strip() for field in PROFILE_FIELDS
    }
    if not all(cleaned.values()):
        raise ValueError("Student ID, name, year, and program are required.")
    return cleaned


def upsert_student(connection: sqlite3.Connection, profile: Dict[str, str]) -> None:
    """Insert the student or update the existing profile (portable upsert)."""
    connection.execute(
        "UPDATE students SET student_name = ?, year_level = ?, college_program = ? "
        "WHERE student_id = ?",
        (
            profile["student_name"],
            profile["year_level"],
            profile["college_program"],
            profile["student_id"],
        ),
    )
    connection.execute(
        "INSERT OR IGNORE INTO students "
        "(student_id, student_name, year_level, college_program) VALUES (?, ?, ?, ?)",
        (
            profile["student_id"],
            profile["student_name"],
            profile["year_level"],
            profile["college_program"],
        ),
    )


def load_student_profiles() -> Dict[str, Dict[str, str]]:
    with database() as connection:
        rows = connection.execute(
            "SELECT student_id, student_name, year_level, college_program "
            "FROM students ORDER BY casefold(student_name), casefold(student_id)"
        ).fetchall()
    return {row["student_id"]: dict(row) for row in rows}


def synchronize_student_profiles() -> Dict[str, Dict[str, str]]:
    """Kept for the recorder apps: ensures the database exists and loads profiles."""
    return load_student_profiles()


def get_student(student_id: str) -> Optional[Dict[str, str]]:
    with database() as connection:
        row = connection.execute(
            "SELECT student_id, student_name, year_level, college_program "
            "FROM students WHERE student_id = ?",
            (student_id,),
        ).fetchone()
    return dict(row) if row else None


def save_student_profile(profile: Dict[str, str]) -> Dict[str, Dict[str, str]]:
    cleaned = clean_profile(profile)
    with database() as connection:
        upsert_student(connection, cleaned)
    return load_student_profiles()


def build_student_suggestions(
    students: Dict[str, Dict[str, str]],
) -> Dict[str, Dict[str, str]]:
    """Map autocomplete labels to profiles; duplicate names get their ID appended."""
    name_counts: Dict[str, int] = {}
    for student in students.values():
        name_key = student["student_name"].casefold()
        name_counts[name_key] = name_counts.get(name_key, 0) + 1

    suggestions = {}
    for student_id, student in sorted(
        students.items(),
        key=lambda item: (item[1]["student_name"].casefold(), item[0].casefold()),
    ):
        name = student["student_name"]
        label = name
        if name_counts[name.casefold()] > 1:
            label = "{} ({})".format(name, student_id)
        suggestions[label] = student
    return suggestions


# ---------------------------------------------------------------------------
# Record CRUD
# ---------------------------------------------------------------------------

def _columns(kind: str):
    try:
        return RECORD_COLUMNS[kind]
    except KeyError:
        raise ValueError("Unknown record type: {}.".format(kind)) from None


def date_column(kind: str) -> str:
    return "date" if kind == "non_compliance" else "date_recorded"


def insert_record(
    connection: sqlite3.Connection, kind: str, student_id: str, values: Dict[str, Any]
) -> int:
    columns = _columns(kind)
    cursor = connection.execute(
        "INSERT INTO {} ({}) VALUES ({})".format(
            kind,
            ", ".join(("student_id",) + columns),
            ", ".join("?" * (len(columns) + 1)),
        ),
        [student_id] + [values[column] for column in columns],
    )
    return cursor.lastrowid


def save_record(kind: str, profile: Dict[str, str], values: Dict[str, Any]) -> int:
    """Save the student profile and the new record in one transaction."""
    cleaned = clean_profile(profile)
    with database() as connection:
        upsert_student(connection, cleaned)
        return insert_record(connection, kind, cleaned["student_id"], values)


def update_record(kind: str, record_id: int, values: Dict[str, Any]) -> None:
    columns = _columns(kind)
    with database() as connection:
        cursor = connection.execute(
            "UPDATE {} SET {} WHERE id = ?".format(
                kind, ", ".join("{} = ?".format(column) for column in columns)
            ),
            [values[column] for column in columns] + [record_id],
        )
        if cursor.rowcount == 0:
            raise ValueError("That record no longer exists.")


def delete_record(kind: str, record_id: int) -> None:
    _columns(kind)
    with database() as connection:
        cursor = connection.execute(
            "DELETE FROM {} WHERE id = ?".format(kind), (record_id,)
        )
        if cursor.rowcount == 0:
            raise ValueError("That record no longer exists.")


def list_records(kind: str, student_id: str) -> List[Dict[str, Any]]:
    columns = _columns(kind)
    with database() as connection:
        rows = connection.execute(
            "SELECT id, {} FROM {} WHERE student_id = ? ORDER BY {} DESC, id DESC".format(
                ", ".join(columns), kind, date_column(kind)
            ),
            (student_id,),
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Dashboard queries (all totals are computed dynamically in SQL)
# ---------------------------------------------------------------------------

_METRICS_SQL = """
SELECT
    s.student_id,
    s.student_name,
    s.year_level,
    s.college_program,
    COALESCE((SELECT SUM(a.absences) FROM attendance a
              WHERE a.student_id = s.student_id), 0) AS absences,
    COALESCE((SELECT SUM(a.excused_absences) FROM attendance a
              WHERE a.student_id = s.student_id), 0) AS excused_absences,
    COALESCE((SELECT SUM(a.late_arrivals) FROM attendance a
              WHERE a.student_id = s.student_id), 0) AS late_arrivals,
    (SELECT COUNT(*) FROM grades g
     WHERE g.student_id = s.student_id AND g.grade > ?) AS high_grades,
    (SELECT COUNT(*) FROM non_compliance n
     WHERE n.student_id = s.student_id) AS non_compliance,
    COALESCE((SELECT SUM(w.hours_assigned) FROM stewardship w
              WHERE w.student_id = s.student_id), 0) AS hours_assigned,
    COALESCE((SELECT SUM(w.hours_accomplished) FROM stewardship w
              WHERE w.student_id = s.student_id), 0) AS hours_accomplished
FROM students s
{where}
ORDER BY casefold(s.student_name), casefold(s.student_id)
"""


def _metrics_from_rows(rows) -> List[Dict[str, Any]]:
    students = []
    for row in rows:
        student = dict(row)
        student["hours_remaining"] = max(
            student["hours_assigned"] - student["hours_accomplished"], 0.0
        )
        students.append(student)
    return students


def search_students(query: str = "") -> List[Dict[str, Any]]:
    """Students whose name or ID contains the query (all students if blank)."""
    escaped = (
        query.strip().casefold()
        .replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
    pattern = "%{}%".format(escaped)
    where = (
        "WHERE casefold(s.student_name) LIKE ? ESCAPE '\\' "
        "OR casefold(s.student_id) LIKE ? ESCAPE '\\'"
    )
    with database() as connection:
        rows = connection.execute(
            _METRICS_SQL.format(where=where),
            (GRADE_ALERT_THRESHOLD, pattern, pattern),
        ).fetchall()
    return _metrics_from_rows(rows)


def get_student_metrics(student_id: str) -> Optional[Dict[str, Any]]:
    with database() as connection:
        rows = connection.execute(
            _METRICS_SQL.format(where="WHERE s.student_id = ?"),
            (GRADE_ALERT_THRESHOLD, student_id),
        ).fetchall()
    metrics = _metrics_from_rows(rows)
    return metrics[0] if metrics else None


def student_details(student_id: str) -> Dict[str, List[str]]:
    """Human-readable lists behind the clickable dashboard counts."""
    with database() as connection:
        grade_rows = connection.execute(
            "SELECT course_code, course_title, grade FROM grades "
            "WHERE student_id = ? AND grade > ? ORDER BY date_recorded, id",
            (student_id, GRADE_ALERT_THRESHOLD),
        ).fetchall()
        violation_rows = connection.execute(
            "SELECT date, violation FROM non_compliance "
            "WHERE student_id = ? ORDER BY date, id",
            (student_id,),
        ).fetchall()

    high_grades = []
    for row in grade_rows:
        course = " ".join(
            part for part in (row["course_code"], row["course_title"]) if part
        )
        high_grades.append(
            "{}: {}".format(course or "Course", format_grade(row["grade"]))
        )
    violations = [
        "{} - {}".format(row["date"] or "Date not recorded",
                         row["violation"] or "Unspecified violation")
        for row in violation_rows
    ]
    return {"high_grades": high_grades, "violations": violations}
