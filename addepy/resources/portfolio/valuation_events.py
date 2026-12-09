"""Valuation events for value-based investments."""

from typing import Any

from ..base import BaseResource


class ValuationEventsResource(BaseResource):
    """Generate valuations for the eligible owners of an investment."""

    def create_valuation_event(
        self,
        event_name: str,
        investment_id: int | str,
        trade_date: str,
        knowledge_date: str,
        estimated_return: float,
        *,
        is_estimate: bool | None = None,
    ) -> dict[str, Any]:
        """Apply a decimal return to the investment's eligible positions.

        Both dates use YYYY-MM-DD. The firm must enable knowledge dates.
        Addepar marks the valuations as estimates by default.
        The returned event includes the per-position results in attributes.valuations.
        """
        attributes: dict[str, Any] = {
            "event_name": event_name,
            "investment_id": investment_id,
            "trade_date": trade_date,
            "knowledge_date": knowledge_date,
            "estimated_return": estimated_return,
        }
        if is_estimate is not None:
            attributes["is_estimate"] = is_estimate
        payload = {"data": {"type": "valuation_events", "attributes": attributes}}
        return self._post("/valuation_events", json=payload).json()["data"]
