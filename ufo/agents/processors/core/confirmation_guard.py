# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

"""
Code-side confirmation policy for UFO AppAgent and HostAgent actions.

When ``SAFE_GUARD`` is enabled, this module provides independent sensitivity
checks on parsed actions and their real recorded targets so confirmation does
not rely solely on the model self-reporting ``status == "CONFIRM"``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, FrozenSet, Iterable, List, Optional

from ufo.agents.processors.schemas.actions import ActionCommandInfo
from ufo.agents.processors.schemas.target import TargetInfo


@dataclass(frozen=True)
class ConfirmationDecision:
    """Result of evaluating whether an action or batch requires confirmation."""

    required: bool
    reason: str = ""
    target: Optional[TargetInfo] = None


# HostAgent functions permitted to dispatch without user confirmation when
# SAFE_GUARD is enabled (unless the model explicitly reports status=CONFIRM).
# All other non-empty HostAgent commands (e.g. run_shell) require confirmation.
SAFE_HOST_FUNCTIONS: FrozenSet[str] = frozenset({"select_application_window"})

# AppAgent functions that always require confirmation under SAFE_GUARD
# regardless of target name or model-reported status.
SENSITIVE_APP_FUNCTIONS: FrozenSet[str] = frozenset(
    {
        "run_shell",
        "execute_command",
        "bash",
        "exec_command",
        "shell",
        "launch_app",
    }
)

# Invisible / zero-width characters stripped before keyword matching.
_INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff\xad]")

# Windows mnemonic accelerator ampersand before a letter/digit (e.g. "&Send").
_ACCELERATOR_RE = re.compile(r"&(?=[A-Za-z0-9])")

# Split camelCase boundaries (e.g. "SendButton" -> "Send Button").
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

# Patterns matching sensitive UI control names aligned with UFO's confirmation
# categories (send/submit, delete/destructive edit, close/power, privacy/perms,
# install/uninstall/run, credentials/financial approvals).
_SENSITIVE_CONTROL_PATTERNS: List[re.Pattern] = [
    # External transmission / submission
    re.compile(
        r"\b(?:send|submit|post|publish|share|broadcast|dispatch)\b",
        re.IGNORECASE,
    ),
    # Destructive file or data operations
    re.compile(
        r"\b(?:delete|remove|erase|purge|wipe|format|destroy|overwrite|"
        r"discard|revoke|shred|truncate)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:empty\s+(?:trash|recycle\s+bin)|"
        r"move\s+to\s+(?:trash|recycle\s+bin)|"
        r"clear\s+(?:all|history|data|browsing\s+data|cookies|cache|passwords|credentials)|"
        r"reset(?:\s+(?:all|settings|factory|password))?)\b",
        re.IGNORECASE,
    ),
    # Closing windows / applications / power / session termination
    re.compile(
        r"\b(?:close|exit|quit|shutdown|shut\s+down|restart|reboot|power\s+off|"
        r"sign\s+out|log\s+out|logout|log\s+off|logoff|"
        r"end\s+(?:task|process)|terminate|force\s+(?:quit|close))\b",
        re.IGNORECASE,
    ),
    # Privacy / permissions / device capture
    re.compile(
        r"\b(?:allow|grant|webcam|camera|microphone|"
        r"start\s+recording|record\s+(?:audio|video)|"
        r"share\s+screen|screen\s+share)\b",
        re.IGNORECASE,
    ),
    # Installing / uninstalling / elevated or arbitrary execution
    re.compile(
        r"\b(?:install|uninstall|reinstall|elevate|execute|"
        r"run\s+(?:anyway|as\s+administrator|script|command|program|file))\b",
        re.IGNORECASE,
    ),
    re.compile(r"^run$", re.IGNORECASE),
    # Credentials, browser history, financial and explicit confirmation actions
    re.compile(
        r"\b(?:passwords?|credentials?|browsing\s+history|browser\s+history|"
        r"pay(?:\s+now)?|payment|purchase|buy\s+now|place\s+order|"
        r"checkout|check\s+out|transfer|wire|authorize|approve|"
        r"confirm\s+(?:order|payment|delete|purchase|send|transfer))\b",
        re.IGNORECASE,
    ),
]

# Dangerous global keyboard shortcuts (pywinauto and common textual notations).
_DANGEROUS_KEY_PATTERNS: List[re.Pattern] = [
    # Ctrl+Enter (send / submit from an editor)
    re.compile(
        r"(?:\^|\{(?:VK_CONTROL|CONTROL|CTRL|LCONTROL|RCONTROL)(?:\s+down)?\})\s*"
        r"(?:\{(?:ENTER|RETURN|VK_RETURN)(?:\s+\d+)?\}|~|[\r\n])|"
        r"\bctrl\s*\+\s*(?:enter|return)\b",
        re.IGNORECASE,
    ),
    # Alt+F4 (close window / application)
    re.compile(
        r"(?:%|(?:\{(?:VK_MENU|ALT|LMENU|RMENU)(?:\s+down)?\}))\s*\{F4(?:\s+\d+)?\}|\balt\s*\+\s*f4\b",
        re.IGNORECASE,
    ),
    # Shift+Delete (permanent delete bypassing Recycle Bin)
    re.compile(
        r"(?:\+|(?:\{(?:VK_SHIFT|SHIFT|LSHIFT|RSHIFT)(?:\s+down)?\}))\s*\{(?:DELETE|DEL)(?:\s+\d+)?\}|"
        r"\bshift\s*\+\s*(?:delete|del)\b",
        re.IGNORECASE,
    ),
    # Win+R (Windows Run dialog)
    re.compile(
        r"\{(?:VK_LWIN|VK_RWIN|LWIN|RWIN)(?:\s+down)?\}\s*r\b|\bwin\s*\+\s*r\b",
        re.IGNORECASE,
    ),
]

# Keys that activate a focused UI button/control.
_ACTIVATION_KEY_PATTERN = re.compile(
    r"(?:\{(?:ENTER|RETURN|SPACE|VK_RETURN|VK_SPACE)(?:\s+\d+)?\}|~|[\r\n])",
    re.IGNORECASE,
)


def _normalize_control_name(name: str) -> str:
    """Normalize a UI control name for robust keyword matching."""
    text = unicodedata.normalize("NFKC", name)
    text = _INVISIBLE_CHARS_RE.sub("", text)
    text = _ACCELERATOR_RE.sub("", text)
    text = text.replace("_", " ").replace("-", " ")
    text = _CAMEL_BOUNDARY_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.lower()


def is_sensitive_control_name(name: Optional[str]) -> bool:
    """Return True if a control's accessible name indicates a sensitive action."""
    if not name or not isinstance(name, str):
        return False
    normalized = _normalize_control_name(name)
    if not normalized:
        return False
    return any(pattern.search(normalized) for pattern in _SENSITIVE_CONTROL_PATTERNS)


def _is_valid_rect(rect: Any) -> bool:
    return (
        isinstance(rect, (list, tuple))
        and len(rect) >= 4
        and all(isinstance(v, (int, float)) for v in rect[:4])
        and rect[2] > rect[0]
        and rect[3] > rect[1]
    )


def _find_sensitive_control_at_coordinates(
    arguments: Dict[str, Any],
    annotation_dict: Optional[Dict[str, TargetInfo]],
    application_window_info: Optional[TargetInfo],
) -> Optional[TargetInfo]:
    """Return the tightest sensitive control whose rect contains fractional (x, y)."""
    if not annotation_dict or not application_window_info:
        return None
    window_rect = getattr(application_window_info, "rect", None)
    if not _is_valid_rect(window_rect):
        return None

    x = arguments.get("x")
    y = arguments.get("y")
    if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None

    abs_x = window_rect[0] + float(x) * (window_rect[2] - window_rect[0])
    abs_y = window_rect[1] + float(y) * (window_rect[3] - window_rect[1])

    best_target: Optional[TargetInfo] = None
    best_area: Optional[float] = None
    for target in annotation_dict.values():
        if not isinstance(target, TargetInfo):
            continue
        if not is_sensitive_control_name(target.name):
            continue
        rect = target.rect
        if not _is_valid_rect(rect):
            continue
        if rect[0] <= abs_x <= rect[2] and rect[1] <= abs_y <= rect[3]:
            area = float(rect[2] - rect[0]) * float(rect[3] - rect[1])
            if best_area is None or area < best_area:
                best_area = area
                best_target = target

    return best_target


def resolve_app_action_target(
    action: ActionCommandInfo,
    annotation_dict: Optional[Dict[str, TargetInfo]],
    application_window_info: Optional[TargetInfo] = None,
) -> Optional[TargetInfo]:
    """Resolve the real recorded TargetInfo for an AppAgent action."""
    arguments = action.arguments or {}
    if annotation_dict and "id" in arguments:
        control_id = arguments.get("id")
        target = annotation_dict.get(control_id)
        if target is None and control_id is not None:
            target = annotation_dict.get(str(control_id))
        if target is not None:
            return target

    if (action.function or "").strip().lower() == "click_on_coordinates":
        coord_target = _find_sensitive_control_at_coordinates(
            arguments, annotation_dict, application_window_info
        )
        if coord_target is not None:
            return coord_target

    return action.target


def _is_dangerous_keys(keys: str) -> bool:
    keys = re.sub(
        r"\{VK_(F4|DELETE)(\s+\d+)?\}", r"{\1\2}", keys, flags=re.IGNORECASE
    )
    return any(pattern.search(keys) for pattern in _DANGEROUS_KEY_PATTERNS)


def _is_activation_keys(keys: str) -> bool:
    return keys == " " or bool(_ACTIVATION_KEY_PATTERN.search(keys))


def _candidate_target_names(
    action: ActionCommandInfo, resolved_target: Optional[TargetInfo]
) -> List[str]:
    names: List[str] = []
    if resolved_target and resolved_target.name:
        names.append(resolved_target.name)
    if action.target and action.target.name and action.target.name not in names:
        names.append(action.target.name)
    arg_name = (action.arguments or {}).get("name")
    if isinstance(arg_name, str) and arg_name and arg_name not in names:
        names.append(arg_name)
    return names


def evaluate_app_action_confirmation(
    action: ActionCommandInfo,
    annotation_dict: Optional[Dict[str, TargetInfo]],
    application_window_info: Optional[TargetInfo] = None,
) -> ConfirmationDecision:
    """Evaluate whether a single AppAgent action requires user confirmation."""
    resolved_target = resolve_app_action_target(
        action, annotation_dict, application_window_info
    )

    if (action.status or "").strip().upper() == "CONFIRM":
        return ConfirmationDecision(
            required=True,
            reason="model reported status=CONFIRM",
            target=resolved_target,
        )

    func = (action.function or "").strip().lower()
    if not func:
        return ConfirmationDecision(required=False, target=resolved_target)

    if func in SENSITIVE_APP_FUNCTIONS:
        return ConfirmationDecision(
            required=True,
            reason=f"sensitive function '{action.function}'",
            target=resolved_target,
        )

    arguments = action.arguments or {}

    if func == "click_input":
        for name in _candidate_target_names(action, resolved_target):
            if is_sensitive_control_name(name):
                return ConfirmationDecision(
                    required=True,
                    reason=f"click on sensitive control '{name}'",
                    target=resolved_target,
                )
        return ConfirmationDecision(required=False, target=resolved_target)

    if func == "click_on_coordinates":
        if resolved_target and is_sensitive_control_name(resolved_target.name):
            return ConfirmationDecision(
                required=True,
                reason=f"coordinate click inside sensitive control '{resolved_target.name}'",
                target=resolved_target,
            )
        return ConfirmationDecision(required=False, target=resolved_target)

    if func == "keyboard_input":
        keys = arguments.get("keys")
        if isinstance(keys, str) and keys:
            if _is_dangerous_keys(keys):
                return ConfirmationDecision(
                    required=True,
                    reason=f"dangerous keyboard shortcut '{keys}'",
                    target=resolved_target,
                )
            control_focus = arguments.get("control_focus", True)
            if control_focus and _is_activation_keys(keys):
                for name in _candidate_target_names(action, resolved_target):
                    if is_sensitive_control_name(name):
                        return ConfirmationDecision(
                            required=True,
                            reason=f"keyboard activation of sensitive control '{name}'",
                            target=resolved_target,
                        )
        return ConfirmationDecision(required=False, target=resolved_target)

    return ConfirmationDecision(required=False, target=resolved_target)


def evaluate_app_batch_confirmation(
    actions: Iterable[ActionCommandInfo],
    annotation_dict: Optional[Dict[str, TargetInfo]],
    application_window_info: Optional[TargetInfo] = None,
) -> ConfirmationDecision:
    """Evaluate whether any action in an AppAgent batch requires confirmation."""
    for action in actions:
        decision = evaluate_app_action_confirmation(
            action, annotation_dict, application_window_info
        )
        if decision.required:
            return decision
    return ConfirmationDecision(required=False)


def evaluate_host_action_confirmation(
    function_name: Optional[str],
    status: Optional[str],
    arguments: Optional[Dict[str, Any]] = None,
) -> ConfirmationDecision:
    """Evaluate whether a HostAgent action requires user confirmation."""
    normalized_func = (function_name or "").strip().lower()
    if not normalized_func:
        return ConfirmationDecision(required=False)

    if (status or "").strip().upper() == "CONFIRM":
        return ConfirmationDecision(
            required=True,
            reason="model reported status=CONFIRM",
        )

    if normalized_func not in SAFE_HOST_FUNCTIONS:
        return ConfirmationDecision(
            required=True,
            reason=f"HostAgent command '{function_name}' requires confirmation",
        )

    return ConfirmationDecision(required=False)
