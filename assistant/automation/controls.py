"""What both systems' desktop and document backends share: the control types worth listing,
the walk cap, the errors, and one control's description. Its own module so that
windows/desktop.py and linux/desktop.py can import it without a circle through
automation/desktop.py."""

from __future__ import annotations

from dataclasses import dataclass

INTERACTIVE_TYPES = {
    "Button", "MenuItem", "ListItem", "Hyperlink", "Edit", "CheckBox", "RadioButton", "TabItem",
    "ComboBox", "TreeItem", "SplitButton", "Slider", "Document",
}
MAX_WALK = 4000  # element cap per search, so huge apps can't stall a lookup


class AutomationError(RuntimeError):
    pass


class OfficeError(RuntimeError):
    """A document couldn't be written (automation/office.py)."""


@dataclass
class ControlInfo:
    control_type: str
    name: str
    auto_id: str

    def row(self) -> str:
        return f"{self.control_type}\t{self.name}\t{self.auto_id}"
