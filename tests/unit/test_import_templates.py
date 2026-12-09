"""Template preparation and submission using local, synthetic records."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from unittest.mock import Mock

import pytest

from addepy.constants import ALL_VALID_IMPORT_TYPES
from addepy.exceptions import ValidationError
from addepy.import_templates import IMPORT_TEMPLATES
from addepy.resources.admin.import_tool import ImportToolResource


def parsed(payload):
    return list(csv.reader(StringIO(payload, newline="")))


def workbook(tmp_path, template, headers, rows, *, title=None):
    excel = pytest.importorskip("openpyxl")
    book = excel.Workbook()
    sheet = book.active
    sheet.title = template.sheet_name
    if template.header_row > 1:
        sheet["B1"] = title or template.title
        sheet["A2"] = "Instructions"
    for row in [headers, *rows]:
        sheet.append(row)
    path = tmp_path / "filled.xlsx"
    book.save(path)
    book.close()
    return path


def test_catalog_maps_all_documented_types_and_identifies_local_layouts():
    assert len(IMPORT_TEMPLATES) == 27
    assert {
        t.import_type for t in IMPORT_TEMPLATES.values()
    } == ALL_VALID_IMPORT_TYPES | {None}
    assert {name for name, t in IMPORT_TEMPLATES.items() if t.import_type is None} == {
        "billable_portfolios_with_payout",
        "derivative_underlying_assets",
        "derivative_underlying_values",
        "report_access",
    }


def test_template_serializes_union_of_keys_and_quotes_values():
    layout = IMPORT_TEMPLATES["billing_fee_adjustments"]
    records = [
        {"Adjustment Name": 'Credit, "December"\nrefund', "Bill ID": "000123"},
        {"Adjustment Amount": Decimal("0.00"), "Bill ID": "000124"},
    ]
    assert parsed(layout.to_csv(iter(records))) == [
        ["Bill ID", "Adjustment Name", "Adjustment Amount"],
        ["000123", 'Credit, "December"\nrefund', ""],
        ["000124", "", "0.00"],
    ]


def test_dynamic_columns_use_real_names_and_appear_in_requested_order():
    layout = IMPORT_TEMPLATES["benchmarks"]
    record = {"My Index": "5%", "Date": "12-08-2026", "Other index": "0.03"}
    with pytest.raises(ValueError, match="My Index"):
        layout.to_csv([record])
    assert parsed(
        layout.to_csv([record], extra_columns=["Other index", "My Index"])
    ) == [
        ["Date", "Other index", "My Index"],
        ["12-08-2026", "0.03", "5%"],
    ]


@pytest.mark.parametrize(
    ("name", "record", "method", "api_type"),
    [
        ("delete_transactions", {"Vendor ID": "0002"}, "DELETE", "DELETE_TRANSACTIONS"),
        ("billing_fee_adjustments", {"Bill ID": "10"}, "POST", "MANUAL_ADJUSTMENTS"),
    ],
)
def test_template_records_use_documented_method_and_dry_run(
    name, record, method, api_type
):
    client = Mock()
    client._request.return_value.json.return_value = {"data": {"id": "job"}}
    assert (
        ImportToolResource(client).create_import([record], IMPORT_TEMPLATES[name])
        == "job"
    )
    call = client._request.call_args.kwargs
    assert call["method"] == method
    assert call["endpoint"] == "/imports"
    assert call["params"] == {
        "import_type": api_type,
        "is_dry_run": "true",
        "ignore_warnings": "false",
    }
    assert call["headers"] == {
        "Accept": "application/json",
        "Content-Type": "text/plain",
    }
    assert parsed(call["data"]) == [list(record), list(record.values())]


def test_invalid_template_inputs_never_submit():
    client = Mock()
    imports = ImportToolResource(client)
    with pytest.raises(ValidationError, match="no API import type"):
        imports.create_import(
            "Report ID,Report Access\n12,firm", IMPORT_TEMPLATES["report_access"]
        )
    for rows in [[], [{}], [{"Misspelled Column": "value"}]]:
        with pytest.raises(ValueError):
            imports.create_import(rows, IMPORT_TEMPLATES["transactions"])
    client._request.assert_not_called()


def test_xlsx_submission_preserves_ids_dates_and_explicitly_blank_fx(tmp_path):
    layout = IMPORT_TEMPLATES["valuations_and_snapshots_with_custom_fx"]
    path = workbook(
        tmp_path,
        layout,
        ["Asset Entity ID", "Trade Date", "Value", "FX Currency", "Custom FX Rate"],
        [["00123", date(2026, 12, 8), 42.25, None, None], [None] * 5],
    )
    client = Mock()
    client._request.return_value.json.return_value = {"data": {"id": "job"}}
    assert ImportToolResource(client).create_import(path, layout) == "job"
    assert parsed(client._request.call_args.kwargs["data"]) == [
        ["Asset Entity ID", "Trade Date", "Value", "FX Currency", "Custom FX Rate"],
        ["00123", "2026-12-08", "42.25", "", ""],
    ]
    assert parsed(layout.read_xlsx(path, date_format="%m-%d-%Y"))[1][1] == "12-08-2026"


def test_example_rows_require_selection_and_prompts_are_omitted(tmp_path):
    layout = IMPORT_TEMPLATES["static_constituent_attributes"]
    path = workbook(
        tmp_path,
        layout,
        layout.columns,
        [[123, "Equity", "Sample"], ["0001", "Cash", None]],
    )
    with pytest.raises(ValueError, match="first_data_row"):
        layout.read_xlsx(path)
    assert parsed(layout.read_xlsx(path, first_data_row=5)) == [
        ["ASM ID", "Asset Class", "Sub Asset Class"],
        ["0001", "Cash", ""],
    ]


def test_xlsx_accepts_named_benchmark_after_replacing_prompt(tmp_path):
    layout = IMPORT_TEMPLATES["benchmarks"]
    path = workbook(
        tmp_path,
        layout,
        ["Date", "My Index", "[Enter benchmark name]"],
        [[date(2026, 12, 8), 0.04]],
    )
    client = Mock()
    client._request.return_value.json.return_value = {"data": {"id": "job"}}
    assert ImportToolResource(client).create_import(path, layout) == "job"
    assert parsed(client._request.call_args.kwargs["data"]) == [
        ["Date", "My Index"],
        ["2026-12-08", "0.04"],
    ]


@pytest.mark.parametrize(
    ("header", "row", "reason"),
    [
        (["Entity ID", None], [123, "missing header"], "column name above cell B4"),
        (
            ["Entity ID", "[Enter attribute name]"],
            [123, "value"],
            "column name above cell B4",
        ),
        (["Entity ID", "Entity ID"], [123, 124], "Duplicate"),
        (["Entity ID", "Price"], [123, "=1+2"], "formula or error in B4"),
        (
            ["Entity ID", "Estimated Return"],
            [123, None],
            "Unknown column 'Estimated Return'",
        ),
    ],
)
def test_xlsx_rejects_ambiguous_or_unrecognized_cells(tmp_path, header, row, reason):
    layout = IMPORT_TEMPLATES["historical_prices"]
    path = workbook(tmp_path, layout, header, [row])
    with pytest.raises(ValueError, match=reason):
        layout.read_xlsx(path)


def test_xlsx_checks_supplier_title_for_overlapping_layouts(tmp_path):
    layout = IMPORT_TEMPLATES["benchmarks"]
    path = workbook(tmp_path, layout, ["Date", "Price"], [[date(2026, 1, 2), 0.01]])
    with pytest.raises(ValueError, match="Workbook title"):
        IMPORT_TEMPLATES["historical_prices"].read_xlsx(path)


def test_first_row_headers_and_explicit_blank_values(tmp_path):
    layout = IMPORT_TEMPLATES["billable_portfolios_with_payout"]
    path = workbook(tmp_path, layout, layout.columns, [[6, 123]])
    assert parsed(layout.read_xlsx(path)) == [
        list(layout.columns),
        ["6", "123", "", "", "", ""],
    ]
