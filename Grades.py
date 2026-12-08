"""Record student course grades (stored in the shared SQLite database)."""

from student_registry import GRADE_OPTIONS, parse_grade
from ui_common import METADATA_FIELDS, BaseRecorderForm, Field, run_standalone


class GradesForm(BaseRecorderForm):
    kind = "grades"
    window_title = "Grade Recorder"
    heading = "Record a Student Grade"
    record_label = "Grade Record"
    instructions = (
        "Choose a grade from the provided scale. "
        "The course code is saved in uppercase."
    )
    saved_message = "Grade record saved."
    fields = METADATA_FIELDS + (
        Field("Course code", "course_code"),
        Field("Course title", "course_title"),
        Field("Grade", "grade", "readonly", GRADE_OPTIONS),
    )

    def parse_field(self, key, field, text):
        if key == "course_code":
            return text.upper()  # e.g. "it101" is stored as "IT101"
        if key == "grade":
            return parse_grade(text)
        return super().parse_field(key, field, text)


FORM_CLASS = GradesForm


def main() -> None:
    run_standalone(GradesForm)


if __name__ == "__main__":
    main()
