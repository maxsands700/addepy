"""Audit trail queries and individual entry lookups."""

from collections.abc import Iterator
from datetime import date, timedelta
import re
from typing import Any, get_args
import warnings

from ...constants import (
    AuditAction,
    AuditObjectType,
    AuditUserType,
    DEFAULT_CONTENT_TYPE,
    DEFAULT_PAGE_LIMIT,
)
from ...exceptions import ProtocolError
from ..base import BaseResource

# Keep the discoverable sets in sync with the public type hints.
AUDIT_ACTIONS = set(get_args(AuditAction))
AUDIT_OBJECT_TYPES = set(get_args(AuditObjectType))
AUDIT_USER_TYPES = set(get_args(AuditUserType))
_DEFAULT_AUDIT_PAGE_SIZE = 5000


def _date_windows(
    start_date: str | None, end_date: str | None, window_days: int
) -> Iterator[tuple[str | None, str | None]]:
    """Split inclusive calendar dates, preserving server defaults and exact timestamps."""
    pattern = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    if (
        start_date is None
        or end_date is None
        or not re.fullmatch(pattern, start_date)
        or not re.fullmatch(pattern, end_date)
    ):
        yield start_date, end_date
        return

    first = date.fromisoformat(start_date)
    last = date.fromisoformat(end_date)
    if first > last:
        raise ValueError("start_date must be on or before end_date")
    while True:
        window_end = first + timedelta(days=min(window_days - 1, (last - first).days))
        yield first.isoformat(), window_end.isoformat()
        if window_end == last:
            return
        first = window_end + timedelta(days=1)


class AuditResource(BaseResource):
    """Read audit entries. Report history and portal alert history are available in the app.

    Addepar documents login_attempt, attribute, transaction, and permission.
    The other 22 AuditObjectType values were accepted in one firm's live tests.
    """

    def get_audit_entry(self, entry_id: str) -> dict[str, Any]:
        """Get an individual audit entry by its opaque ID."""
        return self._get(f"/audit_trail/{entry_id}").json().get("data", {})

    def _window_pages(
        self, attributes: dict[str, Any], page_size: int
    ) -> Iterator[dict[str, Any]]:
        body = {"data": {"type": "audit_trail", "attributes": attributes}}
        seen_links: set[str] = set()
        page_number = 0
        while True:
            response = self._post(
                "/audit_trail",
                json=body,
                params={"page[number]": page_number, "page[size]": page_size},
                headers={"Accept": DEFAULT_CONTENT_TYPE},
                retry=True,  # Audit POSTs only read records.
            )
            try:
                document = response.json()
            except ValueError as exc:
                raise ProtocolError("Expected a JSON:API audit page", response) from exc
            if not isinstance(document, dict) or "data" not in document:
                raise ProtocolError("Expected an audit page containing data", response)
            yield document

            links = document.get("links")
            if links is None:
                return
            if not isinstance(links, dict):
                raise ProtocolError("Expected an audit links object", response)
            next_link = links.get("next")
            if next_link is None:
                return
            if isinstance(next_link, dict):
                next_link = next_link.get("href")
            if not isinstance(next_link, str) or not next_link:
                raise ProtocolError("Expected an audit next page link", response)
            if next_link in seen_links:
                raise ProtocolError(
                    "Audit pagination returned a repeated next page", response
                )
            seen_links.add(next_link)
            page_number += 1

    def iter_audit_logs(
        self,
        object_type: AuditObjectType | str,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        actions: list[AuditAction] | None = None,
        user_type: AuditUserType | None = None,
        users: list[str] | None = None,
        page_size: int = _DEFAULT_AUDIT_PAGE_SIZE,
        window_days: int = 1,
    ) -> Iterator[dict[str, Any]]:
        """Yield audit entries, fetching subsequent pages and windows on demand.

        The server accepts case-insensitive object types. Complete YYYY-MM-DD
        ranges are inclusive and split into windows from the earliest date.
        Omitted bounds and timezone-qualified timestamps pass through unchanged.
        Duplicate IDs yield only their first entry and trigger a RuntimeWarning
        once per query because the server may also have skipped other entries.
        """
        for name, value in (("window_days", window_days), ("page_size", page_size)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        filters: dict[str, Any] = {"object_type": object_type}
        if actions is not None:
            if isinstance(actions, str) or any(
                not isinstance(action, str) or action not in AUDIT_ACTIONS
                for action in actions
            ):
                raise ValueError("actions must contain only Add, Modify, or Remove")
            filters["actions"] = list(actions)
        if user_type is not None:
            filters["user_type"] = user_type
        if users is not None:
            filters["users"] = list(users)

        seen_ids: set[str] = set()
        warned = False
        for start, end in _date_windows(start_date, end_date, window_days):
            attributes = filters.copy()
            if start is not None:
                attributes["start_date"] = start
            if end is not None:
                attributes["end_date"] = end
            pages = self._window_pages(attributes, page_size)
            for entry in self._items(pages, max_items=None):
                entry_id = entry.get("id")
                if entry_id in seen_ids:
                    if not warned:
                        warnings.warn(
                            f"Duplicate audit entry ID for {object_type!r} in window "
                            f"{start or '(server default)'} to {end or '(server default)'}. "
                            "Addepar may also have skipped entries in this query.",
                            RuntimeWarning,
                            stacklevel=2,
                        )
                        warned = True
                    continue
                if entry_id is not None:
                    seen_ids.add(entry_id)
                yield entry

    def query_audit_logs(
        self,
        object_type: AuditObjectType | str,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        actions: list[AuditAction] | None = None,
        user_type: AuditUserType | None = None,
        users: list[str] | None = None,
        page_size: int = _DEFAULT_AUDIT_PAGE_SIZE,
        window_days: int = 1,
    ) -> list[dict[str, Any]]:
        """Collect all entries from iter_audit_logs into a list."""
        return list(
            self.iter_audit_logs(
                object_type,
                start_date,
                end_date,
                actions=actions,
                user_type=user_type,
                users=users,
                page_size=page_size,
                window_days=window_days,
            )
        )

    def query_login_attempts(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        actions: list[AuditAction] | None = None,
        user_type: AuditUserType | None = None,
        users: list[str] | None = None,
        page_limit: int = DEFAULT_PAGE_LIMIT,
        window_days: int = 1,
    ) -> list[dict[str, Any]]:
        """Collect login attempts. page_limit sets the requested page size."""
        return self.query_audit_logs(
            "login_attempt",
            start_date,
            end_date,
            actions=actions,
            user_type=user_type,
            users=users,
            page_size=page_limit,
            window_days=window_days,
        )

    def query_attribute_changes(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        actions: list[AuditAction] | None = None,
        user_type: AuditUserType | None = None,
        users: list[str] | None = None,
        page_limit: int = DEFAULT_PAGE_LIMIT,
        window_days: int = 1,
    ) -> list[dict[str, Any]]:
        """Collect attribute value changes. page_limit sets the requested page size."""
        return self.query_audit_logs(
            "attribute",
            start_date,
            end_date,
            actions=actions,
            user_type=user_type,
            users=users,
            page_size=page_limit,
            window_days=window_days,
        )

    def query_transaction_changes(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        actions: list[AuditAction] | None = None,
        user_type: AuditUserType | None = None,
        users: list[str] | None = None,
        page_limit: int = DEFAULT_PAGE_LIMIT,
        window_days: int = 1,
    ) -> list[dict[str, Any]]:
        """Collect transaction, snapshot, and valuation changes. page_limit sets the requested page size."""
        return self.query_audit_logs(
            "transaction",
            start_date,
            end_date,
            actions=actions,
            user_type=user_type,
            users=users,
            page_size=page_limit,
            window_days=window_days,
        )

    def query_permission_changes(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        *,
        actions: list[AuditAction] | None = None,
        user_type: AuditUserType | None = None,
        users: list[str] | None = None,
        page_limit: int = DEFAULT_PAGE_LIMIT,
        window_days: int = 1,
    ) -> list[dict[str, Any]]:
        """Collect permission changes. page_limit sets the requested page size."""
        return self.query_audit_logs(
            "permission",
            start_date,
            end_date,
            actions=actions,
            user_type=user_type,
            users=users,
            page_size=page_limit,
            window_days=window_days,
        )
