"""Record non-compliance incidents (totals are computed by the dashboard)."""

from student_registry import SIGNED_OPTIONS, today_iso
from ui_common import BaseRecorderForm, Field, run_standalone


class NonComplianceForm(BaseRecorderForm):
    kind = "non_compliance"
    window_title = "Non-Compliance Recorder"
    heading = "Record a Non-Compliance Incident"
    record_label = "Non-Compliance Record"
    instructions = (
        "Date defaults to today; change it to the violation date. "
        "Use YYYY-MM-DD."
    )
    saved_message = "Non-compliance incident saved."
    fields = (
        Field("Date", "date", default=today_iso),
        Field("Violation", "violation"),
        Field("Action taken", "action_taken"),
        Field("Signed", "signed", "readonly", SIGNED_OPTIONS),
        Field("Remarks", "remarks", required=False),
    )


FORM_CLASS = NonComplianceForm


def main() -> None:
    run_standalone(NonComplianceForm)


if __name__ == "__main__":
    main()
