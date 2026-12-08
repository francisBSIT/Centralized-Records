"""Record stewardship assignments (totals are computed by the dashboard)."""

from tkinter import messagebox

from student_registry import format_hours, parse_hours
from ui_common import METADATA_FIELDS, BaseRecorderForm, Field, run_standalone


class StewardshipForm(BaseRecorderForm):
    kind = "stewardship"
    window_title = "Stewardship Recorder"
    heading = "Record a Stewardship Assignment"
    record_label = "Stewardship Record"
    instructions = (
        "Enter assigned and accomplished hours. Totals and remaining hours "
        "are calculated automatically on the dashboard."
    )
    saved_message = "Stewardship record saved."
    fields = METADATA_FIELDS + (
        Field("Stewardship hours assigned", "hours_assigned"),
        Field("Stewardship hours accomplished", "hours_accomplished"),
        Field("Stewardship assignment", "assignment"),
    )

    def parse_field(self, key, field, text):
        if key in ("hours_assigned", "hours_accomplished"):
            return parse_hours(text, field.label)
        return super().parse_field(key, field, text)

    def confirm(self, values):
        assigned = values["hours_assigned"]
        accomplished = values["hours_accomplished"]
        if accomplished > assigned:
            return messagebox.askyesno(
                "Accomplished hours exceed assigned hours",
                "Accomplished hours ({}) are more than assigned hours ({}).\n\n"
                "Save this record anyway?".format(
                    format_hours(accomplished), format_hours(assigned)
                ),
                icon="warning",
                parent=self.window,
            )
        return True


FORM_CLASS = StewardshipForm


def main() -> None:
    run_standalone(StewardshipForm)


if __name__ == "__main__":
    main()
