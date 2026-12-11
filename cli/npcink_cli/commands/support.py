from __future__ import annotations

from ..specs import ArgSpec, CommandSpec
from ._args import LIMIT, OFFSET

DOMAIN = "support"
SUMMARY = "Support requests"

SPECS: tuple[CommandSpec, ...] = (
    CommandSpec(
        "list",
        "/admin/support-requests",
        "List support requests",
        (
            ArgSpec("status", help="support status filter"),
            ArgSpec("topic", help="topic filter"),
            ArgSpec("q", help="free-text query"),
            ArgSpec("attention", help="waiting_for_operator or overdue"),
            ArgSpec("sort", help="risk or updated_at"),
            OFFSET,
            LIMIT,
        ),
    ),
    CommandSpec(
        "get",
        "/admin/support-requests/{request_id}",
        "Support request detail",
        (ArgSpec("request_id", required=True, help="support request id"),),
    ),
    CommandSpec(
        "attachment",
        "/admin/support-requests/{request_id}/attachments/{attachment_id}",
        "Download one attachment to disk without printing its body",
        (
            ArgSpec("request_id", required=True, help="support request id"),
            ArgSpec("attachment_id", required=True, help="attachment id"),
            ArgSpec(
                "output_file",
                required=True,
                help="local file path to write",
                client_only=True,
            ),
        ),
        binary=True,
    ),
)
