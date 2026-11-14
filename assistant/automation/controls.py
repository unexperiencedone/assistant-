"""What every desktop-automation backend shares: the control types worth listing, the walk
cap, the error, and one control's description. Its own module so the Windows backend
(automation/desktop.py) and the Linux one (linux/desktop.py) can both import it without
importing each other."""

from __future__ import annotations

from dataclasses import dataclass

INTERACTIVE_TYPES = {
    "Button", "MenuItem", "ListItem", "Hyperlink", "Edit", "CheckBox", "RadioButton", "TabItem",
    "ComboBox", "TreeItem", "SplitButton", "Slider", "Document",
}
MAX_WALK = 4000  # element cap per search, so huge apps can't stall a lookup


class AutomationError(RuntimeError):
    pass


@dataclass
class ControlInfo:
    control_type: str
    name: str
    auto_id: str

    def row(self) -> str:
        return f"{self.control_type}\t{self.name}\t{self.auto_id}"
