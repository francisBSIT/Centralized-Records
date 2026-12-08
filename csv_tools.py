"""CSV import (with validation), CSV export and legacy-file migration."""

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import student_registry as registry
from student_registry import (
    COLLEGE_PROGRAMS,
    SIGNED_OPTIONS,
    YEAR_LEVELS,
    format_grade,
    format_hours,
    normalize_choice,
    parse_count,
    parse_grade,
    parse_hours,
    parse_iso_date,
    parse_school_year,
    parse_semester,
    today_iso,
)

PROFILE_REQUIRED = ("student_id", "student_name")
METADATA_OPTIONAL = ("date_recorded", "school_year", "semester")

# Old column names (from the CSV-based version) mapped to the new standard names.
HEADER_ALIASES = {
    "course": "college_program",
    "grades": "grade",
    "stewardship_hours": "hours_assigned",
    "stewardship_hours_accomplished": "hours_accomplished",
    "stewardship_assignment": "assignment",
}


# ---------------------------------------------------------------------------
# Row parsers: turn one cleaned CSV row into the values stored in the database
# ---------------------------------------------------------------------------

def _need(row: Dict[str, str], key: str, label: str) -> str:
    value = row.get(key, "")
    if not value:
        raise ValueError("{} is required.".format(label))
    return value


def _metadata(row: Dict[str, str]) -> Dict[str, Any]:
    return {
        "date_recorded": parse_iso_date(
            row.get("date_recorded") or today_iso(), "Date recorded"
        ),
        "school_year": parse_school_year(row.get("school_year", "")),
        "semester": parse_semester(row.get("semester", "")),
    }


def _parse_attendance(row: Dict[str, str]) -> Dict[str, Any]:
    values = _metadata(row)
    for key, label in (
        ("absences", "Absences"),
        ("excused_absences", "Excused absences"),
        ("late_arrivals", "Late arrivals"),
    ):
        values[key] = parse_count(_need(row, key, label), label)
    return values


def _parse_grades(row: Dict[str, str]) -> Dict[str, Any]:
    values = _metadata(row)
    values["course_code"] = _need(row, "course_code", "Course code").upper()
    values["course_title"] = _need(row, "course_title", "Course title")
    values["grade"] = parse_grade(_need(row, "grade", "Grade"))
    return values


def _parse_non_compliance(row: Dict[str, str]) -> Dict[str, Any]:
    return {
        "date": parse_iso_date(_need(row, "date", "Date"), "Date"),
        "violation": _need(row, "violation", "Violation"),
        "action_taken": _need(row, "action_taken", "Action taken"),
        "signed": normalize_choice(
            _need(row, "signed", "Signed"), SIGNED_OPTIONS, "Signed"
        ),
        "remarks": row.get("remarks", ""),
    }


def _parse_stewardship(row: Dict[str, str]) -> Dict[str, Any]:
    values = _metadata(row)
    values["hours_assigned"] = parse_hours(
        _need(row, "hours_assigned", "Assigned hours"), "Assigned hours"
    )
    values["hours_accomplished"] = parse_hours(
        _need(row, "hours_accomplished", "Accomplished hours"), "Accomplished hours"
    )
    values["assignment"] = _need(row, "assignment", "Stewardship assignment")
    return values


@dataclass(frozen=True)
class ImportSpec:
    label: str
    extra_required: Tuple[str, ...]
    optional: Tuple[str, ...]
    parser: Optional[Callable[[Dict[str, str]], Dict[str, Any]]]

    @property
    def required(self) -> Tuple[str, ...]:
        base = PROFILE_REQUIRED
        if self.parser is None:  # students file must carry the whole profile
            base += ("year_level", "college_program")
        return base + self.extra_required


IMPORT_SPECS: Dict[str, ImportSpec] = {
    "students": ImportSpec("Students", (), (), None),
    "attendance": ImportSpec(
        "Attendance",
        ("absences", "excused_absences", "late_arrivals"),
        ("year_level", "college_program") + METADATA_OPTIONAL,
        _parse_attendance,
    ),
    "grades": ImportSpec(
        "Grades",
        ("course_code", "course_title", "grade"),
        ("year_level", "college_program") + METADATA_OPTIONAL,
        _parse_grades,
    ),
    "non_compliance": ImportSpec(
        "Non-Compliance",
        ("date", "violation", "action_taken", "signed"),
        ("year_level", "college_program", "remarks"),
        _parse_non_compliance,
    ),
    "stewardship": ImportSpec(
        "Stewardship",
        ("hours_assigned", "hours_accomplished", "assignment"),
        ("year_level", "college_program") + METADATA_OPTIONAL,
        _parse_stewardship,
    ),
}
IMPORT_LABELS = {spec.label: kind for kind, spec in IMPORT_SPECS.items()}


def describe_import_type(kind: str) -> str:
    spec = IMPORT_SPECS[kind]
    text = "Required columns: {}".format(", ".join(spec.required))
    if spec.optional:
        text += "\nOptional columns: {}".format(", ".join(spec.optional))
    if spec.parser is not None:
        text += (
            "\nYear level / college program may be left out for students already "
            "in the system; otherwise they are required."
        )
    return text


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

@dataclass
class ImportResult:
    kind: str
    file_name: str
    total_rows: int = 0
    imported: int = 0
    skipped: List[Tuple[int, str]] = field(default_factory=list)

    def summary(self, max_skipped: int = 200) -> str:
        lines = [
            "Import type: {}".format(IMPORT_SPECS[self.kind].label),
            "File: {}".format(self.file_name),
            "Rows read: {}".format(self.total_rows),
            "Rows imported: {}".format(self.imported),
            "Rows skipped: {}".format(len(self.skipped)),
        ]
        if self.skipped:
            lines += ["", "Skipped rows (line numbers refer to the CSV file):"]
            for line_number, reason in self.skipped[:max_skipped]:
                lines.append("  Line {}: {}".format(line_number, reason))
            if len(self.skipped) > max_skipped:
                lines.append(
                    "  ... and {} more.".format(len(self.skipped) - max_skipped)
                )
        return "\n".join(lines)


def _normalize_header(name: Optional[str]) -> str:
    return (name or "").strip().lower().replace(" ", "_").replace("-", "_")


def _resolve_profile(
    row: Dict[str, str], known: Dict[str, Dict[str, str]]
) -> Dict[str, str]:
    student_id = _need(row, "student_id", "Student ID")
    student_name = _need(row, "student_name", "Student name")
    existing = known.get(student_id, {})

    year_level = row.get("year_level", "")
    if year_level:
        year_level = normalize_choice(year_level, YEAR_LEVELS, "Year level")
    else:
        year_level = existing.get("year_level", "")
    program = row.get("college_program", "")
    if program:
        program = normalize_choice(program, COLLEGE_PROGRAMS, "College program")
    else:
        program = existing.get("college_program", "")

    if not year_level:
        raise ValueError(
            "Year level is required (it is not in the file and the student is new)."
        )
    if not program:
        raise ValueError(
            "College program is required (it is not in the file and the student is new)."
        )
    return {
        "student_id": student_id,
        "student_name": student_name,
        "year_level": year_level,
        "college_program": program,
    }


def import_csv(path: Path, kind: str) -> ImportResult:
    """Validate every row, then insert the valid ones in a single transaction.

    Raises ValueError for file-level problems (empty file, missing columns).
    Row-level problems never abort the import; they are reported in the result.
    """
    spec = IMPORT_SPECS[kind]
    path = Path(path)
    result = ImportResult(kind=kind, file_name=path.name)

    with path.open("r", newline="", encoding="utf-8-sig") as csv_file:
        reader = csv.reader(csv_file)
        try:
            raw_headers = next(reader)
        except StopIteration:
            raise ValueError("The CSV file is empty.") from None

        headers = [_normalize_header(name) for name in raw_headers]
        for alias, target in HEADER_ALIASES.items():
            if alias in headers and target not in headers:
                headers[headers.index(alias)] = target
        missing = [column for column in spec.required if column not in headers]
        if missing:
            raise ValueError(
                "The CSV is missing required column(s): {}.\nColumns found: {}.".format(
                    ", ".join(missing), ", ".join(h for h in headers if h) or "(none)"
                )
            )

        known = registry.load_student_profiles()
        prepared: List[Tuple[Dict[str, str], Optional[Dict[str, Any]]]] = []
        for raw_row in reader:
            line_number = reader.line_num
            row: Dict[str, str] = {}
            for index, name in enumerate(headers):
                if name and name not in row:
                    value = raw_row[index] if index < len(raw_row) else ""
                    row[name] = value.strip()
            if not any(row.values()):
                continue  # ignore blank lines
            result.total_rows += 1
            try:
                profile = _resolve_profile(row, known)
                values = spec.parser(row) if spec.parser else None
            except ValueError as error:
                result.skipped.append((line_number, str(error)))
                continue
            known[profile["student_id"]] = profile
            prepared.append((profile, values))

    with registry.database() as connection:
        for profile, values in prepared:
            registry.upsert_student(connection, profile)
            if values is not None:
                registry.insert_record(connection, kind, profile["student_id"], values)
    result.imported = len(prepared)
    return result


# ---------------------------------------------------------------------------
# Legacy CSV migration (one-time, from the old append-only CSV version)
# ---------------------------------------------------------------------------

LEGACY_FILES = (
    ("students.csv", "students"),
    ("attendance_records.csv", "attendance"),
    ("grades_records.csv", "grades"),
    ("stewardship_records.csv", "stewardship"),
    ("non_compliance_records.csv", "non_compliance"),
)


def find_legacy_files(directory: Path) -> List[Tuple[Path, str]]:
    return [
        (Path(directory) / name, kind)
        for name, kind in LEGACY_FILES
        if (Path(directory) / name).is_file()
    ]


def migrate_legacy_csvs(directory: Path) -> str:
    """Import the old CSV files; the originals are left untouched."""
    sections = []
    for path, kind in find_legacy_files(directory):
        try:
            sections.append(import_csv(path, kind).summary())
        except (OSError, ValueError, csv.Error) as error:
            sections.append(
                "Could not import {}:\n  {}".format(path.name, error)
            )
    return "\n\n".join(sections)


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

DASHBOARD_EXPORT_COLUMNS = (
    ("student_id", "Student ID"),
    ("student_name", "Student name"),
    ("year_level", "Year level"),
    ("college_program", "College program"),
    ("absences", "Total absences"),
    ("excused_absences", "Total excused absences"),
    ("late_arrivals", "Total late arrivals"),
    ("high_grades", "Grades above 2.5"),
    ("non_compliance", "Non-compliance incidents"),
    ("hours_assigned", "Stewardship hours assigned"),
    ("hours_accomplished", "Stewardship hours accomplished"),
    ("hours_remaining", "Stewardship hours remaining"),
)

_REPORT_SECTIONS = (
    ("Attendance records", "attendance", (
        ("date_recorded", "Date recorded"), ("school_year", "School year"),
        ("semester", "Semester"), ("absences", "Absences"),
        ("excused_absences", "Excused absences"), ("late_arrivals", "Late arrivals"))),
    ("Grade records", "grades", (
        ("date_recorded", "Date recorded"), ("school_year", "School year"),
        ("semester", "Semester"), ("course_code", "Course code"),
        ("course_title", "Course title"), ("grade", "Grade"))),
    ("Non-compliance records", "non_compliance", (
        ("date", "Date"), ("violation", "Violation"),
        ("action_taken", "Action taken"), ("signed", "Signed"),
        ("remarks", "Remarks"))),
    ("Stewardship records", "stewardship", (
        ("date_recorded", "Date recorded"), ("school_year", "School year"),
        ("semester", "Semester"), ("hours_assigned", "Hours assigned"),
        ("hours_accomplished", "Hours accomplished"), ("assignment", "Assignment"))),
)


def _cell(key: str, value: Any) -> str:
    if value is None:
        return ""
    if key == "grade":
        return format_grade(value)
    if key.startswith("hours_"):
        return format_hours(value)
    return str(value)


def export_dashboard_csv(path: Path, students: Sequence[Dict[str, Any]]) -> int:
    """Write the given dashboard rows to a CSV file. Returns the row count."""
    with Path(path).open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow([heading for _key, heading in DASHBOARD_EXPORT_COLUMNS])
        for student in students:
            writer.writerow(
                [_cell(key, student.get(key)) for key, _heading in DASHBOARD_EXPORT_COLUMNS]
            )
    return len(students)


def export_student_report(path: Path, student_id: str) -> None:
    """Write one student's summary followed by each set of their records."""
    metrics = registry.get_student_metrics(student_id)
    if metrics is None:
        raise ValueError("Student {!r} was not found.".format(student_id))
    with Path(path).open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["Student summary"])
        writer.writerow([heading for _key, heading in DASHBOARD_EXPORT_COLUMNS])
        writer.writerow(
            [_cell(key, metrics.get(key)) for key, _heading in DASHBOARD_EXPORT_COLUMNS]
        )
        for title, kind, columns in _REPORT_SECTIONS:
            writer.writerow([])
            writer.writerow([title])
            writer.writerow([heading for _key, heading in columns])
            for record in registry.list_records(kind, student_id):
                writer.writerow([_cell(key, record[key]) for key, _heading in columns])
