"""Reusable expandable toast notification widgets for Textual screens."""

from rich.markup import escape
from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Label, Static

_KIND_ICONS: dict[str, str] = {
    "error": "✗",
    "ok": "✓",
    "info": "•",
}


class _ToastClose(Static):
    """Clickable close badge that dismisses its parent ExpandableToast."""

    def on_click(self, event: events.Click) -> None:
        event.stop()
        toast = self.ancestors_with_self
        for node in toast:
            if isinstance(node, ExpandableToast):
                node.dismiss()
                break


class ExpandableToast(Vertical):
    """Compact toast showing a title header; clicking expands/collapses the full body."""

    def __init__(self, title: str, body: str, *, kind: str = "error") -> None:
        super().__init__(classes=f"toast-card toast-{kind}")
        self.toast_title = title
        self.toast_body = body
        self.kind = kind
        self.expanded = False

    def compose(self) -> ComposeResult:
        icon = _KIND_ICONS.get(self.kind, "•")
        with Horizontal(classes="toast-header"):
            yield Label(f"{icon} {escape(self.toast_title)}", classes="toast-title")
            yield Label("▸", classes="toast-chevron")
            yield _ToastClose("✕", classes="toast-close")
        yield Static(escape(self.toast_body), classes="toast-body")

    def toggle(self) -> None:
        """Toggle visibility of the full toast body message."""
        self.expanded = not self.expanded
        self.set_class(self.expanded, "expanded")
        self.query_one(".toast-body", Static).display = self.expanded
        self.query_one(".toast-chevron", Label).update("▾" if self.expanded else "▸")

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.toggle()

    def dismiss(self) -> None:
        """Remove this toast and hide parent layer if empty."""
        parent = self.parent
        self.remove()
        if parent is not None and len(parent.children) == 0:
            parent.display = False
