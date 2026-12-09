"""Metrics catalog and derived own-store metrics.

Each metric has a unit and a direction: whether a higher value is better for the
store. Direction is None when no judgement is safe. Derived metrics are computed from
base observations and inherit the weakest confidence label of their inputs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from know_your_rival.model import Confidence, Observation, SourceRef, Unit


@dataclass(frozen=True, slots=True)
class MetricSpec:
    name: str
    unit: Unit
    higher_is_better: bool | None
    description: str


CATALOG: dict[str, MetricSpec] = {
    spec.name: spec
    for spec in (
        MetricSpec("orders_count", Unit.COUNT, True, "Orders in the period, excluding canceled orders."),
        MetricSpec("units_sold", Unit.COUNT, True, "Units sold in the period, from line-item quantities."),
        MetricSpec(
            "subtotal_sales",
            Unit.CURRENCY,
            True,
            "Sum of order Subtotal. The field's meaning is unverified (DESIGN.md section 13).",
        ),
        MetricSpec("refunded_amount", Unit.CURRENCY, False, "Sum of Refunded Amount."),
        MetricSpec("average_order_value", Unit.CURRENCY, True, "subtotal_sales divided by orders_count."),
        MetricSpec("refund_rate_pct", Unit.PERCENT, False, "refunded_amount divided by subtotal_sales, x 100."),
        MetricSpec("sessions", Unit.COUNT, True, "Sessions to a listing (Amazon report)."),
        MetricSpec("page_views", Unit.COUNT, True, "Page views of a listing (Amazon report)."),
        MetricSpec("units_ordered", Unit.COUNT, True, "Units ordered for a listing (Amazon report)."),
        MetricSpec(
            "buy_box_percentage",
            Unit.PERCENT,
            True,
            "Share of page views where the offer held the Buy Box.",
        ),
        MetricSpec(
            "unit_session_percentage",
            Unit.PERCENT,
            True,
            "Units ordered divided by sessions, as reported by Amazon.",
        ),
        MetricSpec(
            "ordered_product_sales",
            Unit.CURRENCY,
            True,
            "Ordered product sales for a listing (Amazon report).",
        ),
    )
}


def _weakest(inputs: Sequence[Observation]) -> Confidence:
    if any(obs.confidence is Confidence.ESTIMATED for obs in inputs):
        return Confidence.ESTIMATED
    if any(obs.confidence is Confidence.INFERRED for obs in inputs):
        return Confidence.INFERRED
    return Confidence.ACTUAL


def _period_key(obs: Observation) -> tuple[object, ...]:
    return (obs.entity_type, obs.entity_id, obs.period_start, obs.period_end, obs.marketplace)


def _derived(
    template: Observation,
    metric: str,
    unit: Unit,
    value: Decimal | None,
    reason: str | None,
    currency: str | None,
    inputs: Sequence[Observation],
) -> Observation:
    return Observation(
        entity_type=template.entity_type,
        entity_id=template.entity_id,
        metric=metric,
        value=value,
        unit=unit,
        currency=currency,
        period_start=template.period_start,
        period_end=template.period_end,
        marketplace=template.marketplace,
        confidence=_weakest(inputs),
        source=SourceRef(
            f"derived from {template.source.source_name}",
            template.source.source_file,
            template.source.source_rows,
        ),
        null_reason=reason,
    )


def derive_store_metrics(observations: Sequence[Observation]) -> list[Observation]:
    """Compute average_order_value and refund_rate_pct for each own-store period.

    Unknown inputs stay unknown in the derived metric, with the reason carried forward.
    No value is ever computed by treating an unknown input as zero.
    """
    groups: dict[tuple[object, ...], dict[str, Observation]] = {}
    for obs in observations:
        groups.setdefault(_period_key(obs), {})[obs.metric] = obs

    derived: list[Observation] = []
    for metrics in groups.values():
        orders = metrics.get("orders_count")
        subtotal = metrics.get("subtotal_sales")
        refunded = metrics.get("refunded_amount")
        if orders is None or subtotal is None:
            continue
        template = subtotal
        base_inputs = [orders, subtotal]

        if orders.value is None or subtotal.value is None:
            reason = f"depends on an unknown input: {orders.null_reason or subtotal.null_reason}"
            aov_value = None
        elif orders.value == 0:
            aov_value, reason = None, "no orders in the period"
        else:
            aov_value, reason = subtotal.value / orders.value, None
        derived.append(
            _derived(template, "average_order_value", Unit.CURRENCY, aov_value, reason, subtotal.currency, base_inputs)
        )

        if refunded is None:
            continue
        if refunded.value is None or subtotal.value is None:
            rate_value = None
            rate_reason = f"depends on an unknown input: {refunded.null_reason or subtotal.null_reason}"
        elif subtotal.value == 0:
            rate_value, rate_reason = None, "no sales in the period"
        else:
            rate_value, rate_reason = refunded.value / subtotal.value * Decimal(100), None
        derived.append(
            _derived(
                template,
                "refund_rate_pct",
                Unit.PERCENT,
                rate_value,
                rate_reason,
                None,
                [subtotal, refunded],
            )
        )
    return derived
