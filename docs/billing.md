# Billing

Use `client.billing`; billing resources are absent from `client.admin`.
Routes below are relative to the configured API base. See [client conventions](client.md).

## Fees — `client.billing.fees`

| SDK call | HTTP route | Result |
| --- | --- | --- |
| `get_fee(fee_id, include=None, full_document=False)` | GET `/fees/{id}` | Resource; full document when requested |
| `list_fees(...)`, `iter_fees(...)` | GET `/fees` | List / resource iterator |
| `iter_fee_pages(...)` | GET `/fees` | Full-document iterator |
| `create_fee(attributes, relationships=None)` | POST `/fees` | Resource |
| `create_fees(fees)` | POST `/fees` | List |
| `replace_fee(fee_id, attributes, relationships=None)` | PUT `/fees/{id}` | Resource |
| `replace_fees(fees)` | PUT `/fees` | List |
| `delete_fee(fee_id)` | DELETE `/fees/{id}` | `None` |
| `delete_fees(fee_ids)` | DELETE `/fees` | `None` |
| `get_fee_schedules(fee_id)` | GET `/fees/{id}/fee_schedules` | Expanded schedule list |
| `get_fee_schedule_relationships(fee_id)` | GET `/fees/{id}/relationships/fee_schedules` | Schedule identifier list |

Read options: `include="fee_schedules"`; collections accept `limit` and
`page_limit` (max 500). Page iterators accept `max_pages`, not an item limit.
Item/list helpers omit top-level `included`; use full documents for expansions.

```python
document = client.billing.fees.get_fee(
    fee_id, include="fee_schedules", full_document=True
)
schedules = document.get("included", [])
```

Single creation accepts an attribute dictionary and submits a one-item array.
Bulk creation/replacement accepts JSON:API resources: `{"attributes": {...}}`,
with `id` required for replacement; `type="fees"` may be omitted. Both require
1–500 items. PUT replaces the complete fee. `rate_asset_valuation` is edit-only;
`relationships.fee_schedules` is read-only. Manage assignments through schedules.
Other attributes and relationship keys pass through.

For firms with performance billing enabled, `create_fee` and `replace_fee`
accept `fee_structure="PERFORMANCE"` or `"BENCHMARK"`. Supply the rate tiers,
total return settings and time-weighted return settings in the attributes.
Benchmark fees also require an integer `benchmark_id`. [Addepar Fees](https://developers.addepar.com/docs/fee-rules)

```python
fee = client.billing.fees.create_fee({
    "name": "Performance participation",
    "fee_structure": "PERFORMANCE",
    "scaling": "EVEN",
    "rate_calculation": "TOP",
    "rate_tiers": [{"lower_bound": 0.0, "rate": 0.10}],
    "total_return_settings": {
        "valuation_adjustment_type": "ADJUSTED_VALUE", "accrual_type": "ALL",
        "currency": "USD",
    },
    "twr_settings": {
        "valuation_adjustment_type": "ADJUSTED_VALUE", "accrual_type": "ALL",
        "bucketed": "ONE_MONTH",
    },
})
```

To find attributes available for billing filters, call
`client.portfolio.attributes.iter_attributes(usage="billing_filter")`. Pass the
filter structure in the applicable fee attribute, such as `billable_asset_filters`,
`rate_tier_asset_filters`, or `margin_filter`. [Addepar billing filters](https://developers.addepar.com/docs/fee-rules#filters)

## Fee schedules — `client.billing.fee_schedules`

| SDK call | HTTP route | Result |
| --- | --- | --- |
| `get_fee_schedule(schedule_id, include=None, full_document=False)` | GET `/fee_schedules/{id}` | Resource / full document |
| `list_fee_schedules(...)`, `iter_fee_schedules(...)` | GET `/fee_schedules` | List / resource iterator |
| `iter_fee_schedule_pages(...)` | GET `/fee_schedules` | Full-document iterator |
| `create_fee_schedule(attributes, fee_ids)` | POST `/fee_schedules` | Resource |
| `create_fee_schedules(schedules)` | POST `/fee_schedules` | List |
| `replace_fee_schedule(schedule_id, attributes, fee_ids)` | PUT `/fee_schedules/{id}` | Resource |
| `replace_fee_schedules(schedules)` | PUT `/fee_schedules` | List |
| `delete_fee_schedule(schedule_id)` | DELETE `/fee_schedules/{id}` | `None` |
| `delete_fee_schedules(schedule_ids)` | DELETE `/fee_schedules` | `None` |
| `get_fees(schedule_id)` | GET `/fee_schedules/{id}/fees` | Expanded fee list |
| `get_fee_relationships(schedule_id)` | GET `/fee_schedules/{id}/relationships/fees` | Fee identifier list |
| `add_fees(schedule_id, fee_ids)` | POST `/fee_schedules/{id}/relationships/fees` | `None` |
| `replace_fees(schedule_id, fee_ids)` | PUT `/fee_schedules/{id}/relationships/fees` | `None` |
| `remove_fees(schedule_id, fee_ids)` | DELETE `/fee_schedules/{id}/relationships/fees` | `None` |

Reads mirror fee options with `include="fees"`; page size max 500.
Create a fee, then pass its ID when creating the schedule.

```python
billing = client.billing
fee = billing.fees.create_fee({
    "name": "Annual management fee",
    "fee_structure": "FLAT",
    "scaling": "EVEN",
    "margin_handling_method": "USE_VALUE",
    "asset_valuation": {
        "method": "ON_BILL_DATE",
        "adjustment_type": "NONE",
        "accrual_type": "NONE",
    },
    "flat_fee_amount": 2500.0,
    "flat_fee_apply_to": "DIRECT_OWNER",
})
schedule_attributes = {
    "name": "Quarterly USD",
    "currency": "USD",
    "interval": "QUARTERLY",
    "billing_period_cycle_start_month": 1,
    "timing": "IN_ARREARS",
    "rounding": "NONE",
}
schedule = billing.fee_schedules.create_fee_schedule(
    schedule_attributes, fee_ids=[fee["id"]]
)
```

Bulk items contain `attributes` plus
`relationships.fees.data=[{"type": "fees", "id": fee_id}]`.
`type="fee_schedules"` may be omitted; replacement additionally requires `id`.
Supply all retained attributes and visible fees on PUT. When team permissions
are enabled, Addepar preserves inaccessible fees. A full update of a schedule
whose fees are all hidden can use an empty visible fee list. Schedules also
accept `min_max_fee_proration_enabled` to prorate minimum and maximum fees.

Pass the IDs to unlink to `remove_fees(schedule_id, fee_ids)`. Earlier SDK
versions accepted just the schedule ID. Relationship writes require a nonempty
list of fee IDs, and the schedule must retain a visible fee if it had one.
[Addepar fee schedule relationships](https://developers.addepar.com/docs/fee-schedules#delete-fee-association-with-fee-schedule)

## Billable portfolios — `client.billing.billable_portfolios`

| SDK call | HTTP route | Result |
| --- | --- | --- |
| `get_billable_portfolio(portfolio_id)` | GET `/billable_portfolios/{id}` | Resource |
| `list_billable_portfolios(...)`, `iter_billable_portfolios(...)` | GET `/billable_portfolios` | List / resource iterator |
| `create_billable_portfolio(schedule_id, entity_id=..., group_id=..., payout_rule_id=None)` | POST `/billable_portfolios` | ID string |
| `create_billable_portfolios(portfolios)` | POST `/billable_portfolios` | List |
| `update_fee_schedule(billable_portfolio_id, fee_schedule_id)` | PATCH `/billable_portfolios/{id}/relationships/fee_schedules` | `None` |
| `update_fee_schedules(schedules)` | PATCH `/billable_portfolios/relationships/fee_schedules` | `None` |
| `update_performance_settings(portfolio_id, performance_start_date_mode, *, custom_start_date=None)` | PATCH `/billable_portfolios/{id}/performance_settings` | `None` |
| `archive_billable_portfolio(billable_portfolio_id)` | DELETE `/billable_portfolios/{id}/relationships/fee_schedules` | `None` |
| `archive_billable_portfolios(portfolio_ids)` | DELETE `/billable_portfolios/relationships/fee_schedules` | `None` |
| `update_payout_rule(portfolio_id, rule_id)` | PATCH `/billable_portfolios/{id}/relationships/payout_rule` | `None` |
| `remove_payout_rule(portfolio_id)` | DELETE `/billable_portfolios/{id}/relationships/payout_rule` | `None` |

Creation requires `schedule_id` and exactly one of `entity_id` / `group_id`.
Bulk input is attribute dictionaries, not JSON:API resources:
`[{"schedule_id": "2", "entity_id": "1", "payout_rule_id": "3"}]`.
Bulk reassignment takes `{portfolio_id: schedule_id}`; reassignment/archive
accept 1–500 portfolios and require the firm feature. Assigning a schedule can
restore an archived portfolio. Lists/iterators accept `limit`, `page_limit`.

With performance billing enabled, Addepar returns `attributes.performance_settings`
on portfolio reads. Set them after creation. The custom modes `CUSTOM_ALWAYS` and
`CUSTOM_THEN_PRIOR_BILLS` require a date. Omit the date for `PERIOD_START_ALWAYS`
and `NEXT_PERIOD_THEN_PRIOR_BILLS`. [Addepar billable portfolios](https://developers.addepar.com/docs/billing#update-performance-settings)

The SDK uses PATCH as specified in Addepar's endpoint table and operation
description. The request example on that page labels the same operation DELETE.

```python
client.billing.billable_portfolios.update_performance_settings(
    portfolio_id, "CUSTOM_ALWAYS", custom_start_date="2026-07-01"
)
```

## Payouts

Recipients use `client.billing.payout_recipients`; rules use
`client.billing.payout_rules`.

| SDK call | HTTP route | Result |
| --- | --- | --- |
| `get_payout_recipient(recipient_id)` | GET `/billing/payout/recipients/{id}` | Resource |
| `list_payout_recipients(...)`, `iter_payout_recipients(...)` | GET `/billing/payout/recipients` | List / resource iterator |
| `create_payout_recipient(attributes)` | POST `/billing/payout/recipients` | Resource |
| `create_payout_recipients(recipients)` | POST `/billing/payout/recipients` | List |
| `replace_payout_recipient(recipient_id, attributes)` | PUT `/billing/payout/recipients/{id}` | Resource |
| `delete_payout_recipient(recipient_id)` | DELETE `/billing/payout/recipients/{id}` | `None` |
| `delete_payout_recipients(recipient_ids)` | DELETE `/billing/payout/recipients` | `None` |
| `get_payout_rule(rule_id)` | GET `/billing/payout/rules/{id}` | Resource |
| `list_payout_rules(...)`, `iter_payout_rules(...)` | GET `/billing/payout/rules` | List / resource iterator |
| `create_payout_rule(attributes)` | POST `/billing/payout/rules` | Resource |
| `create_payout_rules(rules)` | POST `/billing/payout/rules` | List |
| `replace_payout_rule(rule_id, attributes)` | PUT `/billing/payout/rules/{id}` | Resource |
| `delete_payout_rule(rule_id)` | DELETE `/billing/payout/rules/{id}` | `None` |
| `delete_payout_rules(rule_ids)` | DELETE `/billing/payout/rules` | `None` |

Collections accept `search`, `limit`, `page_limit`; rules also accept
`recipient_ids=[...]`. These wrappers handle plain `offset`/`limit` pagination.
Single writes take attributes; bulk creation takes resource dictionaries with
`attributes` and optional `type` (`payout_recipient` / `payout_rule`). PUT replaces
all attributes. Recipient PUT omits body `id`; rule PUT includes it. Bulk delete
helpers take ID lists. Single responses unwrap one-item arrays when needed.

Use a numeric recipient ID in each split. With team permissions enabled, the
caller must be able to view every recipient in the rule, including nested splits.

```python
rule = client.billing.payout_rules.create_payout_rule({
    "name": "Advisor split",
    "splits": [{"recipient": {"id": int(recipient_id)},
                "distribution_type": "PERCENTAGE", "distribution_amount": 100.0,
                "children": []}],
})
```

Source: [fees/schedules](../addepy/resources/billing/fees.py),
[billable portfolios](../addepy/resources/billing/billable_portfolios.py),
[payouts](../addepy/resources/billing/payouts.py).

## Billing team permissions

When Billing team permissions are enabled, fees, schedules, payout recipients
and payout rules accept `access_config` in the attributes. For example,
`{"access_level": "TEAMS", "team_id": 123}` assigns the resource to a team.
Admins can assign `{"access_level": "VIEW_ALL"}`. Omitting `access_config` or
passing `None` uses the caller's default on create and preserves the current
assignment on update. A non-admin on several teams must select a team on create.
Single-resource GETs expose the assignment. Lists contain the resources the
caller can view and omit the assignment field. [Fees](https://developers.addepar.com/docs/fee-rules) · [Fee schedules](https://developers.addepar.com/docs/fee-schedules) · [Payout recipients](https://developers.addepar.com/docs/payout-recipients) · [Payout rules](https://developers.addepar.com/docs/payout-rules)
