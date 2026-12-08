"""Record attendance totals by student (stored in the shared SQLite database)."""

from student_registry import parse_count
from ui_common import METADATA_FIELDS, BaseRecorderForm, Field, run_standalone


class AttendanceForm(BaseRecorderForm):
    kind = "attendance"
    window_title = "Attendance Recorder"
    heading = "Record Student Attendance"
    record_label = "Attendance Record"
    instructions = (
        "Select a saved name to fill in student details. "
        "Enter whole-number totals for the period you are recording."
    )
    notes = (
        "Note: every saved record is ADDED to the student's running totals "
        "(absences, excused absences and late arrivals). Existing counts are "
        "never replaced. To correct a mistake, edit or delete the entry from "
        "Manage Student Records on the dashboard."
    )
    saved_message = "Attendance record saved and added to the student's total."
    fields = METADATA_FIELDS + (
        Field("Absences", "absences"),
        Field("Excused absences", "excused_absences"),
        Field("Late arrivals", "late_arrivals"),
    )

    def parse_field(self, key, field, text):
        if key in ("absences", "excused_absences", "late_arrivals"):
            return parse_count(text, field.label)
        return super().parse_field(key, field, text)


FORM_CLASS = AttendanceForm


def main() -> None:
    run_standalone(AttendanceForm)


if __name__ == "__main__":
    main()
