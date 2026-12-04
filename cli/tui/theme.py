"""Minimalist, monochrome terminal theme inspired by Ollama and modern CLI tools."""

import io
import json
import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.text import Text
from textual.geometry import Size
from textual.screen import Screen
from textual.theme import Theme

# Centralized monochrome color tokens
COLOR_PRIMARY = "#ffffff"
COLOR_FOREGROUND = "#e5e5e5"
COLOR_TEXT = "#d4d4d4"
COLOR_SECONDARY = "#a3a3a3"
COLOR_MUTED = "#737373"
COLOR_DIM = "#525252"
COLOR_SUBTLE = "#444444"
COLOR_RULE = "#333333"

# Subtle semantic accents for log readability
COLOR_SUCCESS = "#4ade80"
COLOR_WARNING = "#fbbf24"
COLOR_ERROR = "#f87171"
COLOR_INFO = "#38bdf8"

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_AUDIT_LOG_RE = re.compile(
    r"(?:(?P<svc>[a-zA-Z0-9_.-]+)\s*\|\s*)?"  # optional Docker service prefix
    r"(?P<ip>\S+)\s+-\s+\[(?P<ts>[^\]]+)\]\s+"
    r'"(?P<method>[A-Z]+)\s+(?P<path>\S+)\s+[^"]*"\s+'
    r"status=(?P<status>\d{3})\s+bytes=(?P<bytes>\d+)\s+"
    r'rt=(?P<rt>\S+)\s+urt="(?P<urt>[^"]*)"\s+'
    r'ssl="(?P<ssl>[^"]*)"\s+country="(?P<country>[^"]*)"'
)
_NGINX_ERR_RE = re.compile(
    r"(?:(?P<svc>[a-zA-Z0-9_.-]+)\s*\|\s*)?"
    r"(?P<dt>\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})\s+"
    r"\[(?P<level>[a-z]+)\]\s+\d+#\d+:\s+(?:\*\d+\s+)?(?P<msg>.+)$"
)
_NOISY_NGINX_TOKENS = (
    "docker-entrypoint",
    "/docker-entrypoint.d/",
    "configuration complete; ready for start up",
    "start worker process",
    'using the "epoll" event method',
    "limiting requests, excess:",
)
_KV_LINE_RE = re.compile(r"^(\s*)([A-Za-z0-9 _./-]+?)\s*:\s+(.+)$")

# Custom sober theme eliminating all default purple/violet accents
OLLAMA_THEME = Theme(
    name="ollama-dark",
    primary="#ffffff",
    secondary="#737373",
    accent="#ffffff",
    foreground="#e5e5e5",
    background="#000000",
    surface="#0a0a0a",
    panel="#000000",
    boost="#141414",
    dark=True,
)

TUI_CSS = """
Screen {
    layers: base toast;
    background: #000000;
    color: #ffffff;
    layout: vertical;
    align-horizontal: center;
}

/* Header bar */
.tui-header {
    dock: top;
    width: 100%;
    height: 3;
    background: #000000;
    border-bottom: solid #1f1f1f;
    padding: 0 4;
}

Screen.-narrow .tui-header {
    padding: 0 2;
}

Screen.-short .tui-header {
    height: 2;
}

.tui-header-title {
    width: 1fr;
    height: 100%;
    content-align: left middle;
    text-style: bold;
    color: #ffffff;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

.tui-header-meta {
    width: auto;
    max-width: 48%;
    height: 100%;
    content-align: right middle;
    color: #666666;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

/* Content log container */
.tui-content {
    width: 100%;
    max-width: 152;
    height: 1fr;
    background: #000000;
    padding: 1 4;
}

Screen.-narrow .tui-content {
    padding: 1 2;
}

Screen.-short .tui-content {
    padding: 0 2;
}

Screen.-xs .tui-content {
    padding: 0 1;
}

.tui-log {
    background: #000000;
    color: #d4d4d4;
    scrollbar-color: #333333 #000000;
    scrollbar-size: 1 1;
}

/* Main dashboard centered hero + vertical left buttons + wider right log block */
.main-hero {
    width: 100%;
    max-width: 152;
    height: auto;
    background: #000000;
    padding: 0 4;
    content-align: center middle;
    text-align: center;
}

Screen.-narrow .main-hero {
    padding: 0 2;
}

Screen.-xs .main-hero {
    padding: 0 1;
}

#main_workspace {
    width: 100%;
    max-width: 156;
    height: 1fr;
    background: #000000;
    padding: 0 4;
}

Screen.-spacious-v #main_workspace {
    padding: 1 4 0 4;
}

Screen.-narrow #main_workspace,
Screen.-short #main_workspace {
    padding: 0 2;
}

Screen.-xs #main_workspace {
    padding: 0 1;
}

#main_menu_list {
    width: 2fr;
    min-width: 46;
    max-width: 56;
    height: 100%;
    overflow-y: auto;
    background: #000000;
    padding-right: 2;
    scrollbar-color: #333333 #000000;
    scrollbar-size: 1 1;
}

Screen.-narrow #main_menu_list {
    width: 45%;
    min-width: 43;
    max-width: 48;
    padding-right: 1;
}

#main_menu_list > .menu-card {
    height: 4;
    min-height: 3;
    max-height: 4;
    width: 100%;
    margin: 0 0 1 0;
    padding: 0 2;
    content-align: left middle;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

Screen.-compact-v #main_menu_list > .menu-card {
    margin: 0;
}

Screen.-short #main_menu_list > .menu-card,
Screen.-dash-stacked #main_menu_list > .menu-card {
    height: 2;
    min-height: 2;
    max-height: 2;
    border: none;
    border-left: thick #333333;
    background: #0a0a0a;
    padding: 0 1;
    margin: 0 0 1 0;
}

Screen.-short #main_menu_list > .menu-card:hover,
Screen.-dash-stacked #main_menu_list > .menu-card:hover {
    border: none;
    border-left: thick #888888;
    background: #121212;
}

Screen.-short #main_menu_list > .menu-card:focus,
Screen.-dash-stacked #main_menu_list > .menu-card:focus {
    border: none;
    border-left: thick #ffffff;
    background: #181818;
}

Screen.-short #main_menu_list > .menu-card-wide {
    margin-bottom: 0;
}

/* Stacked 2-col card grid + full-width console for netbooks / narrow / very short terminals */
Screen.-dash-stacked #main_workspace {
    layout: vertical;
}

Screen.-dash-stacked #main_menu_list {
    layout: grid;
    grid-size: 2;
    grid-gutter: 1 1;
    width: 100%;
    min-width: 0;
    max-width: 100%;
    height: auto;
    max-height: 9;
    padding-right: 0;
    margin-bottom: 1;
}

Screen.-dash-stacked #main_menu_list > .menu-card {
    margin: 0;
}

Screen.-dash-stacked.server-screen #main_menu_list {
    grid-gutter: 0 1;
}

#main_menu_list > .menu-card-active {
    border: solid #4ade80;
    background: #0a140e;
}

Screen.-short #main_menu_list > .menu-card-active,
Screen.-dash-stacked #main_menu_list > .menu-card-active {
    border: none;
    border-left: thick #4ade80;
    background: #0b1910;
}

Screen.-dash-stacked #main_menu_list > .menu-card-wide {
    column-span: 2;
}

Screen.-dash-stacked #main_output_container {
    width: 100%;
    height: 1fr;
    min-height: 6;
}

Screen.-tiny #main_menu_list {
    grid-size: 3;
    grid-gutter: 1 1;
    max-height: 6;
    margin-bottom: 0;
}

Screen.-tiny.server-screen #main_menu_list {
    grid-gutter: 0 1;
    max-height: 8;
}

Screen.-tiny.server-screen #main_menu_list > .menu-card-wide {
    column-span: 3;
}

Screen.-tiny.client-screen #main_menu_list {
    grid-size: 2;
}

Screen.-tiny.-xs #main_menu_list {
    grid-size: 2;
    grid-gutter: 0 1;
}

Screen.-tiny.-xs.server-screen #main_menu_list > .menu-card-wide {
    column-span: 2;
}

#main_output_container {
    width: 3fr;
    height: 100%;
    background: #060606;
    border: solid #242424;
    padding: 0;
}

.log-panel-header {
    height: 2;
    width: 100%;
    background: #101010;
    border-bottom: solid #242424;
    padding: 0 2;
}

Screen.-narrow .log-panel-header,
Screen.-short .log-panel-header {
    padding: 0 1;
}

.log-panel-title {
    width: 1fr;
    height: 100%;
    content-align: left middle;
    text-style: bold;
    color: #e5e5e5;
    padding-right: 1;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

.log-panel-badge {
    width: auto;
    height: 100%;
    content-align: right middle;
    color: #737373;
    text-wrap: nowrap;
}

#main_log,
#server_log,
#client_log {
    height: 1fr;
    background: #060606;
    padding: 1 2;
}

Screen.-narrow #main_log,
Screen.-narrow #server_log,
Screen.-narrow #client_log,
Screen.-short #main_log,
Screen.-short #server_log,
Screen.-short #client_log {
    padding: 0 1;
}

/* Compact animated step-loader bar below log header */
.step-loader-bar {
    height: 2;
    width: 100%;
    background: #0c0c0c;
    border-bottom: solid #242424;
    padding: 0 2;
    display: none;
}

Screen.-narrow .step-loader-bar,
Screen.-short .step-loader-bar {
    padding: 0 1;
}

.step-loader-bar.step-ok {
    border-bottom: solid #1f3b2c;
}

.step-loader-bar.step-err {
    border-bottom: solid #3b1f1f;
}

.step-loader-left {
    width: 1fr;
    height: 100%;
    content-align: left middle;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

.step-loader-dots {
    width: auto;
    height: 100%;
    content-align: right middle;
}

/* Click-to-copy command bar at bottom of log console */
.copy-cmd-bar {
    height: auto;
    min-height: 2;
    width: 100%;
    background: #101010;
    border-top: solid #242424;
    padding: 0 2;
    display: none;
}

Screen.-narrow .copy-cmd-bar,
Screen.-short .copy-cmd-bar {
    padding: 0 1;
}

.copy-cmd-bar:hover {
    background: #171717;
    border-top: solid #38bdf8;
}

.copy-cmd-bar.copied {
    background: #0d1f16;
    border-top: solid #4ade80;
}

.copy-cmd-text {
    width: 1fr;
    height: auto;
    padding: 0 1 0 0;
}

.copy-cmd-btn {
    width: auto;
    height: auto;
    content-align: right middle;
}

/* Slash command selector popup above bottom input panel */
#command_palette {
    height: auto;
    max-height: 9;
    width: 100%;
    max-width: 148;
    margin: 0 4;
    background: #080808;
    border: solid #262626;
    color: #e5e5e5;
    display: none;
    scrollbar-color: #333333 #080808;
    scrollbar-size: 1 1;
}

Screen.-narrow #command_palette {
    margin: 0 2;
}

Screen.-xs #command_palette {
    margin: 0 1;
}

Screen.-short #command_palette {
    max-height: 6;
}

Screen.-tiny #command_palette {
    max-height: 4;
}

#command_palette > .option-list--option-highlighted {
    background: #1a1a1a;
    color: #ffffff;
    text-style: bold;
}

/* 3-column spacious cards grid for carousel */
#conversations_grid {
    layout: grid;
    grid-size: 3 1;
    grid-gutter: 2;
    width: 100%;
    max-width: 152;
    height: 1fr;
    padding: 1 4 0 4;
    align: center middle;
    background: #000000;
}

Screen.-narrow #conversations_grid {
    grid-gutter: 1;
    padding: 0 2;
}

Screen.-short #conversations_grid {
    padding: 0 2;
}

Screen.-xs #conversations_grid {
    grid-size: 1 3;
    grid-gutter: 1;
    padding: 0 1;
}

.conv-card {
    height: 100%;
    max-height: 24;
    width: 100%;
    background: #080808;
    border: solid #262626;
    padding: 1 2;
    overflow-y: hidden;
}

Screen.-narrow .conv-card,
Screen.-short .conv-card {
    padding: 0 1;
}

Screen.-xs .conv-card {
    padding: 0 2;
    max-height: 10;
}

.conv-card:hover {
    border: solid #555555;
    background: #0f0f0f;
}

.conv-card:focus {
    border: solid #ffffff;
    background: #141414;
}

.card-new {
    border: dashed #333333;
    content-align: center middle;
    text-align: center;
}

.card-new:hover {
    border: dashed #737373;
    background: #0f0f0f;
}

/* Dot matrix pagination bar */
#pagination_dots {
    width: 100%;
    max-width: 152;
    height: 1;
    text-align: center;
    background: #000000;
    color: #ffffff;
    margin: 0;
    padding: 0 2;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

/* Compact feedback log container below carousel */
#inbox_log_container {
    width: 100%;
    max-width: 152;
    height: 3;
    background: #000000;
    padding: 0 4;
}

Screen.-narrow #inbox_log_container {
    padding: 0 2;
}

Screen.-short #inbox_log_container {
    height: 2;
    padding: 0 2;
}

Screen.-tiny #inbox_log_container {
    height: 1;
    padding: 0 1;
}

#inbox_log {
    height: 100%;
    background: #000000;
    color: #888888;
}

/* Bottom dock containing optional slash command palette + 5-row input panel */
.tui-bottom-dock {
    dock: bottom;
    width: 100%;
    height: auto;
    align-horizontal: center;
    background: #000000;
}

.tui-bottom-panel {
    width: 100%;
    height: 5;
    background: #000000;
    border-top: solid #1f1f1f;
    align: center middle;
    padding: 0;
}

.tui-input-row {
    width: 100%;
    height: auto;
    align-horizontal: center;
}

.tui-input-wrapper {
    width: 84%;
    max-width: 120;
    height: auto;
}

Screen.-narrow .tui-input-wrapper {
    width: 96%;
}

Screen.-xs .tui-input-wrapper {
    width: 98%;
}

.tui-input {
    width: 100%;
    height: 3;
    background: #0c0c0c;
    border: solid #262626;
    color: #ffffff;
    padding: 0 2;
}

.tui-input:focus {
    border: solid #525252;
    background: #121212;
}

.tui-input > .input--placeholder {
    color: #525252;
    text-style: italic;
}

.tui-status-bar {
    width: 100%;
    height: 1;
    text-align: center;
    color: #525252;
    padding: 0 2;
    margin-top: 0;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}

Screen.-narrow .tui-status-bar {
    padding: 0 1;
}

Screen.-tiny .tui-bottom-panel {
    height: 3;
}

Screen.-tiny .tui-bottom-panel .tui-input {
    height: 1;
    border: none;
    background: #141414;
    padding: 0 1;
}

/* Modal dialog for creating a new conversation */
NewConversationModal {
    align: center middle;
    background: rgba(0, 0, 0, 0.78);
}

#new_conv_dialog {
    width: 58;
    max-width: 94%;
    height: auto;
    max-height: 92%;
    overflow-y: auto;
    background: #080808;
    border: solid #333333;
    padding: 1 2;
    scrollbar-color: #333333 #080808;
    scrollbar-size: 1 1;
}

Screen.-short #new_conv_dialog {
    padding: 0 2;
}

.modal-title {
    text-style: bold;
    color: #ffffff;
    margin-bottom: 1;
}

.modal-label {
    color: #a3a3a3;
    margin-top: 1;
}

.modal-hint {
    color: #666666;
    margin-top: 1;
    margin-bottom: 1;
}

.modal-error {
    color: #ffffff;
    text-style: bold;
    height: auto;
    margin-bottom: 1;
}

.modal-buttons {
    height: auto;
    align: right middle;
    margin-top: 1;
}

Screen.-short .modal-title,
Screen.-short .modal-error {
    margin-bottom: 0;
}

Screen.-short .modal-label,
Screen.-short .modal-buttons {
    margin-top: 0;
}

Screen.-short .modal-hint {
    margin-top: 0;
    margin-bottom: 0;
}

.modal-buttons > Button {
    margin-left: 1;
    background: #141414;
    color: #e5e5e5;
    border: solid #333333;
}

.modal-buttons > Button:hover {
    background: #1f1f1f;
    border: solid #737373;
}

.modal-buttons > Button.-primary {
    background: #ffffff;
    color: #000000;
    border: solid #ffffff;
    text-style: bold;
}

#user_chips_grid {
    layout: grid;
    grid-size: 3;
    grid-gutter: 1;
    height: auto;
    max-height: 9;
    overflow-y: auto;
    margin-top: 1;
    margin-bottom: 1;
    scrollbar-color: #333333 #080808;
    scrollbar-size: 1 1;
}

Screen.-short #user_chips_grid {
    max-height: 6;
    margin-top: 0;
    margin-bottom: 0;
}

Screen.-xs #user_chips_grid {
    grid-size: 2;
}

.user-chip {
    width: 100%;
    height: 3;
    background: #121212;
    color: #a3a3a3;
    border: solid #333333;
    content-align: center middle;
    text-align: center;
}

.user-chip:hover {
    border: solid #737373;
    color: #ffffff;
}

.user-chip.selected {
    background: #ffffff;
    color: #000000;
    border: solid #ffffff;
    text-style: bold;
}

.user-chip.locked {
    background: #e5e5e5;
    color: #000000;
    border: solid #ffffff;
    text-style: bold;
}

/* Initial 2-button role selection screen */
RoleSelectScreen {
    align: center middle;
}

#role_split {
    width: 100%;
    max-width: 140;
    height: 100%;
    max-height: 36;
    background: #000000;
    padding: 2 3;
}

Screen.-narrow #role_split,
Screen.-short #role_split {
    padding: 1 2;
}

Screen.-xs #role_split {
    layout: vertical;
    padding: 1 1;
}

.role-big-btn {
    width: 1fr;
    height: 100%;
    margin: 0 1;
    background: #080808;
    color: #e5e5e5;
    border: solid #333333;
    text-style: bold;
    content-align: center middle;
    text-align: center;
}

Screen.-xs .role-big-btn {
    width: 100%;
    height: 1fr;
    margin: 1 0;
}

.role-big-btn:hover {
    background: #141414;
    border: solid #888888;
    color: #ffffff;
}

.role-big-btn:focus {
    background: #181818;
    border: solid #ffffff;
    color: #ffffff;
}

/* Client connection screen */
#connect_wrapper {
    width: 100%;
    height: 100%;
    align: center middle;
    overflow-y: auto;
    background: #000000;
    padding: 1 2;
}

Screen.-narrow #connect_wrapper,
Screen.-short #connect_wrapper {
    padding: 0 1;
}

#connect_panel {
    width: 112;
    max-width: 96%;
    height: auto;
    max-height: 96%;
    overflow-y: auto;
    background: #080808;
    border: solid #333333;
    padding: 1 2;
    scrollbar-color: #333333 #080808;
    scrollbar-size: 1 1;
}

Screen.-short #connect_panel {
    padding: 0 2;
}

Screen.-short #connect_panel > .modal-buttons {
    margin-top: 0;
}

Screen.-short #connect_panel .tui-input {
    height: 1;
    border: none;
    padding: 0 1;
}

Screen.-short #connect_panel .ngrok-sep {
    height: 1;
}

#connect_panel > .modal-title {
    margin-bottom: 0;
}

#connect_panel > .modal-hint {
    margin-top: 0;
    margin-bottom: 0;
}

#connect_panel > .modal-label,
.connect-col-wide > .modal-label,
.connect-col-narrow > .modal-label,
.connect-col-env > .modal-label {
    margin-top: 0;
}

.connect-row {
    width: 100%;
    height: auto;
}

.connect-col-wide {
    width: 1fr;
    height: auto;
    padding-right: 1;
}

.connect-col-narrow {
    width: 24;
    height: auto;
}

.connect-col-env {
    width: 1fr;
    height: auto;
}

Screen.-xs .connect-row {
    layout: vertical;
}

Screen.-xs .connect-col-wide,
Screen.-xs .connect-col-narrow,
Screen.-xs .connect-col-env {
    width: 100%;
    padding-right: 0;
    padding-left: 0;
}

#conn_mode,
#conn_ngrok_domain,
#conn_env_domain,
#conn_country {
    width: 100%;
    height: auto;
}

#ngrok_parts_row {
    width: 100%;
    height: auto;
    align: left middle;
}

.ngrok-part-input {
    width: 1fr;
    min-width: 7;
    padding: 0 1;
    text-align: center;
}

.ngrok-sep {
    width: auto;
    height: 3;
    content-align: center middle;
    color: #737373;
    padding: 0 0;
}

#conn_mode > SelectCurrent,
#conn_ngrok_domain > SelectCurrent,
#conn_env_domain > SelectCurrent,
#conn_country > SelectCurrent {
    background: #0c0c0c;
    border: solid #262626;
    color: #ffffff;
}

#conn_mode:focus > SelectCurrent,
#conn_ngrok_domain:focus > SelectCurrent,
#conn_env_domain:focus > SelectCurrent,
#conn_country:focus > SelectCurrent {
    border: solid #525252;
    background: #121212;
}

#conn_mode > SelectOverlay,
#conn_ngrok_domain > SelectOverlay,
#conn_env_domain > SelectOverlay,
#conn_country > SelectOverlay {
    width: 100%;
    max-height: 10;
    background: #080808;
    border: solid #333333;
    color: #e5e5e5;
}

#conn_preview,
#conn_status {
    width: 100%;
    height: auto;
    margin-top: 1;
}

Screen.-short #conn_preview,
Screen.-short #conn_status {
    margin-top: 0;
}

#conn_status {
    display: none;
}

/* Expandable toast notification overlay */
#toast_layer {
    layer: toast;
    width: 100%;
    height: auto;
    align: right top;
    padding: 1 2;
    display: none;
}

Screen.-narrow #toast_layer {
    padding: 1 1;
}

.toast-card {
    width: 52;
    max-width: 92%;
    height: auto;
    margin-bottom: 1;
    background: #0d0d0d;
    border: solid #525252;
    padding: 0 1;
}

Screen.-narrow .toast-card {
    width: 44;
    max-width: 94%;
}

.toast-card.toast-error {
    border: solid #ffffff;
}

.toast-header {
    width: 100%;
    height: auto;
}

.toast-title {
    width: 1fr;
    height: auto;
    text-style: bold;
    color: #ffffff;
}

.toast-chevron {
    width: auto;
    height: auto;
    color: #a3a3a3;
    padding: 0 1;
}

.toast-close {
    width: auto;
    height: auto;
    color: #737373;
}

.toast-close:hover {
    color: #ffffff;
}

.toast-body {
    width: 100%;
    height: auto;
    color: #d4d4d4;
    border-top: solid #262626;
    margin-top: 1;
    padding-top: 1;
    display: none;
}
"""


def apply_responsive_classes(screen: Screen[Any], size: Size | None = None) -> tuple[int, int]:
    """Toggle responsive viewport breakpoint classes on a Textual screen."""
    target = size or screen.size
    w, h = target.width, target.height
    is_server = screen.has_class("server-screen")
    screen.set_class(w < 108, "-narrow")
    screen.set_class(w < 76, "-xs")
    screen.set_class(w >= 145, "-wide")
    screen.set_class(h < (39 if is_server else 35), "-short")
    screen.set_class(h < (45 if is_server else 40), "-compact-v")
    screen.set_class(h > (44 if is_server else 40), "-spacious-v")
    screen.set_class(h < 23, "-tiny")
    screen.set_class(w < 96 or h < (28 if is_server else 25), "-dash-stacked")
    return w, h


def _sender_and_content_tags(sender: str, content: str, current_user: str) -> tuple[str, str]:
    """Return Rich-formatted (sender_tag, content_tag) using monochrome hierarchy."""
    safe_sender = escape(sender)
    safe_content = escape(content)
    if sender == current_user:
        return f"[bold {COLOR_PRIMARY}]{safe_sender}[/]", f"[{COLOR_PRIMARY}]{safe_content}[/]"
    return f"[bold {COLOR_SECONDARY}]{safe_sender}[/]", f"[{COLOR_TEXT}]{safe_content}[/]"


ARGENTINA_TZ = timezone(timedelta(hours=-3))


def format_argentina_time(raw_ts: str, fmt: str = "%H:%M:%S") -> str:
    """Convert an ISO 8601, Nginx access, or Nginx error timestamp to Argentina time (UTC-3)."""
    ts = raw_ts.strip()
    if not ts:
        return ""

    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        for pattern in ("%d/%b/%Y:%H:%M:%S %z", "%d/%b/%Y:%H:%M:%S", "%Y/%m/%d %H:%M:%S"):
            try:
                dt = datetime.strptime(ts, pattern)
                break
            except ValueError:
                continue

    if dt is not None:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(ARGENTINA_TZ).strftime(fmt)

    if len(ts) >= 19 and ts[10] in ("T", " "):
        return ts[11:16] if fmt == "%H:%M" else ts[11:19]
    return ts


_CODE_SPLIT_RE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")
_LATEX_MATH_RE = re.compile(r"\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)")


def protect_math_in_markdown(raw_text: str) -> str:
    """Protect LaTeX bracketed math (\\[...\\], \\(...\\)) outside code spans from Markdown mangling."""

    def _escape_math(match: re.Match[str]) -> str:
        return re.sub(r"([\\*_`\[\]])", r"\\\1", match.group(0))

    parts = _CODE_SPLIT_RE.split(raw_text)
    for idx in range(0, len(parts), 2):
        parts[idx] = _LATEX_MATH_RE.sub(_escape_math, parts[idx])
    return "".join(parts)


def render_ai_markdown(raw_text: str) -> Markdown | Text:
    """Render AI Markdown safely, protecting math brackets and falling back to plain Text if blank."""
    cleaned = raw_text.strip()
    if not cleaned:
        return Text("(sin contenido)", style=f"dim {COLOR_MUTED}")
    try:
        md = Markdown(protect_math_in_markdown(cleaned), code_theme="ansi_dark")
        probe = Console(width=80, file=io.StringIO(), no_color=True, highlight=False)
        probe.print(md)
        if probe.file.getvalue().strip():  # type: ignore[union-attr]
            return md
    except Exception:
        pass
    return Text(cleaned, style=COLOR_TEXT)


def format_chat_message(sender: str, content: str, created_at: str, current_user: str) -> str:
    """Renders a chat message with sober, high-contrast monospace formatting."""
    time_str = format_argentina_time(created_at)
    user_tag, msg_text = _sender_and_content_tags(sender, content, current_user)
    return f"[dim {COLOR_MUTED}]{time_str}[/]  {user_tag}  {msg_text}"


def format_message_preview(
    sender: str,
    content: str,
    created_at: str,
    current_user: str,
    *,
    max_len: int = 26,
) -> str:
    """Renders a compact one-line message preview for inbox cards."""
    raw_content = content.replace("\n", " ").strip()
    limit = max(8, max_len)
    preview = raw_content[:limit] + ("..." if len(raw_content) > limit else "")
    time_str = format_argentina_time(created_at, fmt="%H:%M") if created_at else ""
    time_tag = f"[dim #666666]{time_str}[/] " if time_str else ""
    sender_tag, content_tag = _sender_and_content_tags(sender[:10], preview, current_user)
    return f"{time_tag}{sender_tag}: {content_tag}"


def format_system_event(text: str) -> str:
    """Renders system directives or info messages in a muted style."""
    return f"[italic {COLOR_MUTED}]✦ {text}[/]"


def format_section_header(title: str) -> str:
    """Renders a timestamped section divider header for the log console."""
    ts = datetime.now(ARGENTINA_TZ).strftime("%H:%M:%S")
    return (
        f"\n[dim {COLOR_DIM}]{ts}[/]  "
        f"[bold {COLOR_INFO}]▸ {escape(title)}[/]\n"
        f"[dim {COLOR_RULE}]{'─' * 56}[/]"
    )


def format_status_ok(text: str) -> str:
    """Renders a success indicator line."""
    return f"[bold {COLOR_SUCCESS}]✓ {escape(text)}[/]"


def format_status_err(text: str) -> str:
    """Renders an error indicator line."""
    return f"[bold {COLOR_ERROR}]✗ {escape(text)}[/]"


def _http_status_color(code: int) -> str:
    """Return semantic hex color for an HTTP status code."""
    if 200 <= code < 300:
        return COLOR_SUCCESS
    if code == 101 or 300 <= code < 400:
        return COLOR_INFO
    if code in (413, 429):
        return COLOR_WARNING
    return COLOR_ERROR


def format_log_line(line: str) -> str:
    """Format a tester or diagnostic output line with clear semantic hierarchy."""
    clean = _ANSI_ESCAPE_RE.sub("", line).rstrip()
    if not clean:
        return ""

    stripped = clean.strip()

    # Major dividers (===...===)
    if set(stripped) <= {"=", "─", "-"} and len(stripped) >= 8:
        return f"[dim {COLOR_RULE}]{escape(clean)}[/]"

    # Subsection headers (─── ... ───)
    if stripped.startswith("───") and stripped.endswith("───"):
        title = stripped.strip("─ ")
        return f"\n[bold {COLOR_INFO}]▸ {escape(title)}[/]"

    # Numbered stage headers like "[1] Client ➔ ..." or "[1/7] HTTP -> HTTPS Redirection"
    if re.match(r"^\[\d+(?:/\d+)?\]\s+", stripped):
        return f"\n[bold {COLOR_PRIMARY}]{escape(stripped)}[/]"

    # Explicit pass / ok lines
    if stripped.startswith(("✓", "[OK]")):
        return f"[{COLOR_SUCCESS}]{escape(clean)}[/]"

    # Explicit failure / error / down lines
    if stripped.startswith(("✗", "[ERR]", "[DOWN]")):
        return f"[{COLOR_ERROR}]{escape(clean)}[/]"

    # Warning lines
    if stripped.startswith("!"):
        return f"[{COLOR_WARNING}]{escape(clean)}[/]"

    # Step / info bullet lines
    if stripped.startswith("•"):
        return f"[{COLOR_INFO}]•[/] [{COLOR_FOREGROUND}]{escape(stripped[1:].lstrip())}[/]"

    # Simulation verdict lines
    if stripped.startswith(("[GeoIP]", "[IP Block]", "[DDoS Burst]", "[Payload >5M]")):
        if (
            "BLOCKED (403)" in stripped
            or "REJECTED (413)" in stripped
            or "throttled (429)" in stripped
        ):
            return f"[bold {COLOR_WARNING}]{escape(clean)}[/]"
        if "ALLOWED (200)" in stripped:
            return f"[{COLOR_SUCCESS}]{escape(clean)}[/]"
        return f"[{COLOR_ERROR}]{escape(clean)}[/]"

    # Summary table rows ("Test Name ... ✓ APROBADO / ✓ PASSED" / "✗ FALLÓ / ✗ FAILED")
    for ok_tok in ("✓ APROBADO", "✓ PASSED"):
        if ok_tok in stripped:
            head = clean.replace(ok_tok, "")
            return f"[{COLOR_FOREGROUND}]{escape(head)}[/][bold {COLOR_SUCCESS}]{ok_tok}[/]"
    for err_tok in ("✗ FALLÓ", "✗ FAILED"):
        if err_tok in stripped:
            head = clean.replace(err_tok, "")
            return f"[{COLOR_FOREGROUND}]{escape(head)}[/][bold {COLOR_ERROR}]{err_tok}[/]"

    # Rate-limit summary line
    if (
        stripped.startswith(("Resultados:", "Results:"))
        and "(200)" in stripped
        and "(429)" in stripped
    ):
        return f"[bold {COLOR_INFO}]{escape(clean)}[/]"

    # Manual verification command hint
    if stripped.startswith("Probar manual:"):
        _, _, cmd_text = stripped.partition(":")
        return (
            f"[bold {COLOR_INFO}]Probar manual:[/] [{COLOR_PRIMARY}]{escape(cmd_text.strip())}[/]"
        )

    # Indented JSON/Response lines
    if stripped.startswith(("Respuesta:", "Response:", "429 Payload:")):
        label, _, rest = stripped.partition(":")
        indent = clean[: len(clean) - len(clean.lstrip())]
        return f"{indent}[dim {COLOR_MUTED}]{escape(label)}:[/] [dim {COLOR_TEXT}]{escape(rest.strip())}[/]"

    # Key: Value metadata lines
    kv_match = _KV_LINE_RE.match(clean)
    if kv_match:
        indent, key, val = kv_match.groups()
        val_color = COLOR_FOREGROUND
        if key.strip() in ("Estado", "Código de estado", "Status", "Status Code"):
            code_match = re.match(r"(\d{3})", val.strip())
            if code_match:
                val_color = _http_status_color(int(code_match.group(1)))
        elif key.strip() == "TLS Handshake":
            val_color = COLOR_SUCCESS if "TLS" in val else COLOR_WARNING
        return f"{indent}[dim {COLOR_SECONDARY}]{escape(key)}:[/] [{val_color}]{escape(val)}[/]"

    return f"[{COLOR_TEXT}]{escape(clean)}[/]"


def _format_ports_summary(publishers: Any, service: str) -> str:
    """Format Docker Compose Publishers JSON into a compact port string."""
    if not isinstance(publishers, list) or not publishers:
        return "interno :8000" if service in ("chat-service", "ai-service") else "sin puertos"
    seen: list[str] = []
    for pub in publishers:
        if not isinstance(pub, dict):
            continue
        pub_port = pub.get("PublishedPort")
        tgt_port = pub.get("TargetPort")
        if pub_port and tgt_port:
            entry = f":{pub_port}→{tgt_port}"
            if entry not in seen:
                seen.append(entry)
    return ", ".join(seen) if seen else "interno :8000"


def format_container_ps_output(raw_output: str) -> list[str]:
    """Parse `docker compose ps --format json` into compact, readable rows."""
    cleaned = _ANSI_ESCAPE_RE.sub("", raw_output).strip()
    if not cleaned:
        return [
            f"[dim {COLOR_MUTED}]No hay contenedores activos en este stack.[/]  "
            f"[dim {COLOR_DIM}]Usá \\[1] o /up para iniciar los servicios.[/]"
        ]

    records: list[dict[str, Any]] = []
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            records = [r for r in parsed if isinstance(r, dict)]
        elif isinstance(parsed, dict):
            records = [parsed]
    except ValueError:
        for line in cleaned.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    records.append(item)
            except ValueError:
                records = []
                break

    if not records:
        return format_docker_compose_output(cleaned)

    lines = [
        f"[dim {COLOR_MUTED}]{'SERVICIO':<16} {'ESTADO':<22} {'PUERTOS'}[/]",
    ]
    for rec in records:
        service = str(rec.get("Service") or rec.get("Name") or "unknown")
        state = str(rec.get("State") or "").lower()
        health = str(rec.get("Health") or "").lower()
        status_text = str(rec.get("Status") or state or "unknown")
        ports = _format_ports_summary(rec.get("Publishers"), service)

        if health == "healthy" or (state == "running" and not health):
            dot_color = COLOR_SUCCESS
            badge = "HEALTHY" if health == "healthy" else "RUNNING"
        elif health == "starting" or state in ("restarting", "created"):
            dot_color = COLOR_WARNING
            badge = (health or state).upper()
        else:
            dot_color = COLOR_ERROR
            badge = (health or state or "DOWN").upper()

        short_status = status_text.replace(" (healthy)", "").replace(" (unhealthy)", "")
        state_col = f"{badge} ({short_status})" if short_status else badge
        lines.append(
            f"[bold {dot_color}]●[/] [bold {COLOR_PRIMARY}]{escape(service):<14}[/] "
            f"[{dot_color}]{escape(state_col):<22}[/] "
            f"[dim {COLOR_SECONDARY}]{escape(ports)}[/]"
        )
    return lines


def format_docker_compose_output(raw_output: str) -> list[str]:
    """Clean and colorize Docker Compose lifecycle output (up, down, stop, start, build)."""
    cleaned = _ANSI_ESCAPE_RE.sub("", raw_output)
    result: list[str] = []
    seen_recent: set[str] = set()
    seen_container_events: set[str] = set()

    for raw_line in cleaned.splitlines():
        # Handle carriage-return progress updates by keeping the final segment
        if "\r" in raw_line:
            raw_line = raw_line.rsplit("\r", 1)[-1]
        line = raw_line.strip()
        if not line:
            continue
        lower = line.lower()

        # Skip noisy Docker progress header repetitions
        if line.startswith("[+] Running ") and line in seen_recent:
            continue
        seen_recent.add(line)

        # Deduplicate container lifecycle events (started, stopped, removed, etc.)
        # Docker often emits the same event to both stdout and stderr
        container_event_match = None
        for prefix in ("container ", "✔ container ", "✗ container "):
            if lower.startswith(prefix):
                container_event_match = line
                break
        if container_event_match and container_event_match in seen_container_events:
            continue
        if container_event_match:
            seen_container_events.add(container_event_match)

        if any(tok in lower for tok in ("error", "failed", "unhealthy", "cannot ", "conflict")):
            result.append(f"[{COLOR_ERROR}]  ✗ {escape(line)}[/]")
        elif any(tok in lower for tok in ("started", "running", "healthy", "created", "built")):
            result.append(f"[{COLOR_SUCCESS}]  ● {escape(line)}[/]")
        elif any(tok in lower for tok in ("stopped", "removed", "stopping", "removing")):
            result.append(f"[{COLOR_WARNING}]  ○ {escape(line)}[/]")
        else:
            result.append(f"[dim {COLOR_SECONDARY}]  {escape(line)}[/]")

    return result


_NGINX_STATUS_NOTES: dict[int, str] = {
    101: "WS",
    301: "redirect",
    302: "redirect",
    403: "bloqueado",
    413: "payload >5M",
    429: "limitado",
    502: "upstream caído",
    503: "no disponible",
    504: "timeout",
}


def parse_nginx_filter(raw_filter: str | None = None) -> tuple[bool, str | None, str]:
    """Parse user filter for Nginx records into (exclude_health, query_token, display_label)."""
    raw = (raw_filter or "").strip()
    if not raw:
        return True, None, "sin /health"

    lower = raw.lower()
    if lower in ("all", "todo", "todos", "*"):
        return False, None, "todos"
    if lower == "health":
        return False, "/health", "solo /health"
    if lower in ("err", "error", "errors", "fallos", "bloqueados", "blocked"):
        return False, "__errors__", "solo errores/bloqueos"
    if lower.isdigit() and len(lower) == 3:
        return False, f"status={lower}", f"HTTP {lower}"
    return ("health" not in lower), lower, f"filtro: {raw}"


def _matches_nginx_query(
    *,
    query: str | None,
    raw_lower: str,
    status: int | None = None,
    is_error: bool = False,
) -> bool:
    """Return True if an Nginx record satisfies the optional filter token."""
    if not query:
        return True
    if query == "__errors__":
        return is_error or (status is not None and status >= 400)
    if query.startswith("status="):
        return status is not None and str(status) == query[7:]
    return query in raw_lower


def format_nginx_audit_lines(
    raw_output: str,
    limit: int | None = None,
    *,
    exclude_health: bool = False,
    query: str | None = None,
) -> list[str]:
    """Format Nginx access and connection/error records into scannable connection rows."""
    try:
        cleaned = _ANSI_ESCAPE_RE.sub("", raw_output)
        lines: list[str] = []
        skipped_health = 0
        norm_query = query.strip().lower() if query else None

        for raw_line in cleaned.splitlines():
            line = raw_line.strip()
            if not line:
                continue

            lower = line.lower()
            match = _AUDIT_LOG_RE.search(line)
            if match:
                path = match.group("path")
                status = int(match.group("status"))
                if exclude_health and status < 400 and path.rstrip("/").endswith("/health"):
                    skipped_health += 1
                    continue
                if not _matches_nginx_query(query=norm_query, raw_lower=lower, status=status):
                    continue

                ts_raw = match.group("ts")
                time_part = format_argentina_time(ts_raw)
                if time_part == ts_raw and ":" in ts_raw:
                    time_part = ts_raw.split(":", 1)[1].split()[0]
                status_color = _http_status_color(status)
                method = match.group("method")
                ip = match.group("ip")
                rt = match.group("rt")
                ssl_raw = match.group("ssl")
                ssl_proto = ssl_raw.split("/")[0] if ssl_raw and ssl_raw != "-/-" else "HTTP"
                country = match.group("country").strip()
                country_tag = (
                    f"  [dim {COLOR_SECONDARY}]geo={escape(country)}[/]"
                    if country and country != "-"
                    else ""
                )
                note = _NGINX_STATUS_NOTES.get(status)
                note_tag = f"  [{status_color}]({note})[/]" if note else ""

                lines.append(
                    f"[dim {COLOR_DIM}]{escape(time_part)}[/] "
                    f"[bold {status_color}][{status}][/] "
                    f"[bold {COLOR_INFO}]{escape(method):<4}[/] "
                    f"[{COLOR_PRIMARY}]{escape(path)}[/]  "
                    f"[dim {COLOR_MUTED}]{escape(ip)} • {escape(ssl_proto)} • {escape(rt)}s[/]"
                    f"{country_tag}{note_tag}"
                )
                continue

            if any(tok in lower for tok in _NOISY_NGINX_TOKENS):
                continue

            if exclude_health and "/health" in lower:
                skipped_health += 1
                continue

            err_match = _NGINX_ERR_RE.search(line)
            if err_match:
                level = err_match.group("level").lower()
                if level == "notice":
                    continue
                is_err = level != "warn"
                if not _matches_nginx_query(query=norm_query, raw_lower=lower, is_error=is_err):
                    continue
                t_part = format_argentina_time(err_match.group("dt"))
                msg = err_match.group("msg").strip()
                color = COLOR_WARNING if level == "warn" else COLOR_ERROR
                tag = "WARN" if level == "warn" else "ERR"
                lines.append(
                    f"[dim {COLOR_DIM}]{escape(t_part)}[/] "
                    f"[bold {color}][{tag}][/] [{color}]{escape(msg)}[/]"
                )
                continue

            if "[error]" in lower or "[emerg]" in lower or "[crit]" in lower:
                if _matches_nginx_query(query=norm_query, raw_lower=lower, is_error=True):
                    lines.append(f"[{COLOR_ERROR}]{escape(line)}[/]")
            elif "[warn]" in lower:
                if _matches_nginx_query(query=norm_query, raw_lower=lower, is_error=False):
                    lines.append(f"[{COLOR_WARNING}]{escape(line)}[/]")

        if limit and limit > 0:
            lines = lines[-limit:]

        if not lines:
            if skipped_health > 0:
                return [
                    f"[dim {COLOR_MUTED}]Sin registros fuera de /health "
                    f"(se ocultaron {skipped_health} consultas /health; usá /nginx all para verlas).[/]"
                ]
            if norm_query:
                return [
                    f"[dim {COLOR_MUTED}]Sin registros de Nginx para el filtro '{escape(norm_query)}'.[/]"
                ]
            return [f"[dim {COLOR_MUTED}]Sin registros recientes de Nginx.[/]"]

        if skipped_health > 0:
            lines.append(
                f"[dim {COLOR_DIM}]• {skipped_health} consulta(s) /health ocultadas  "
                f"•  /nginx all (ver todo)  •  /nginx <filtro>[/]"
            )
        return lines
    except Exception as err:
        return [f"[{COLOR_ERROR}]✗ Error formateando registros de Nginx: {escape(str(err))}[/]"]


def format_command_help(header: str, commands: list[tuple[str, str]]) -> list[str]:
    """Formats a consistent command help block for RichLog."""
    lines = [f"\n[bold {COLOR_PRIMARY}]{escape(header)}[/]"]
    for cmd_name, desc in commands:
        lines.append(f"  [bold {COLOR_FOREGROUND}]{escape(cmd_name):<20}[/] {escape(desc)}")
    lines.append("")
    return lines


def format_card(title: str, shortcut: str, description: str) -> str:
    """Formats a menu card in the sober terminal dashboard."""
    return (
        f"[bold {COLOR_PRIMARY}]{shortcut}[/] "
        f"[bold {COLOR_FOREGROUND}]{title:<18}[/] "
        f"[dim {COLOR_MUTED}]{description}[/]"
    )


def format_dot_matrix(current_page: int, total_pages: int, *, compact: bool = False) -> str:
    """Renders a dot matrix pagination carousel indicator."""
    if total_pages <= 1:
        return f"[bold {COLOR_PRIMARY}]●[/]"
    dots = [
        f"[bold {COLOR_PRIMARY}]●[/]" if i == current_page else f"[dim {COLOR_SUBTLE}]○[/]"
        for i in range(total_pages)
    ]
    dots_str = ("  " if compact else "   ").join(dots)
    if compact:
        return (
            f"[dim {COLOR_DIM}]Pág {current_page + 1}/{total_pages}  •  [/]"
            f"{dots_str}"
            f"[dim {COLOR_DIM}]  •  \\[←/→][/]"
        )
    return (
        f"[dim {COLOR_DIM}]PAGE {current_page + 1}/{total_pages}   •   [/]"
        f"{dots_str}"
        f"[dim {COLOR_DIM}]   •   \\[← / PgUp] Prev  •  \\[→ / PgDn] Next[/]"
    )
