"""CSV layouts from Addepar's Import Tool workbooks."""

import csv
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from io import StringIO
from itertools import islice
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .constants import AddeparImportType


@dataclass(frozen=True)
class ImportTemplate:
    """Workbook columns and the corresponding documented API import type, if any."""

    import_type: AddeparImportType | None
    columns: tuple[str, ...]
    sheet_name: str = "Template"
    header_row: int = 3
    example_rows: int = 0
    title: str | None = None

    def to_csv(
        self,
        rows: Iterable[Mapping[str, Any]],
        *,
        extra_columns: Sequence[str] = (),
    ) -> str:
        """Serialize records in template order, including only the supplied fields.

        Use extra_columns for firm-specific names and additional repeated fields.
        Square-bracketed workbook prompts must be replaced with actual names.
        """
        allowed = self._allowed_columns(extra_columns)
        records = []
        used = set()
        for index, row in enumerate(rows, 1):
            if not isinstance(row, Mapping):
                raise TypeError(
                    f"Import record {index} must be a mapping of column names to values"
                )
            record = dict(row)
            for name in record:
                if name not in allowed:
                    raise ValueError(
                        f"Unknown column {name!r} in record {index}. "
                        "Declare additional named fields in extra_columns."
                    )
            if not any(
                value is not None and str(value).strip() for value in record.values()
            ):
                raise ValueError(f"Import record {index} is empty")
            records.append(record)
            used.update(record)
        if not records:
            raise ValueError("The template has no data rows")

        stream = StringIO(newline="")
        writer = csv.DictWriter(
            stream, fieldnames=[name for name in allowed if name in used]
        )
        writer.writeheader()
        writer.writerows(records)
        return stream.getvalue()

    def _allowed_columns(self, extra_columns: Sequence[str]) -> dict[str, None]:
        if isinstance(extra_columns, str):
            raise TypeError("Pass extra_columns as a sequence of column names")
        allowed = dict.fromkeys(
            name for name in self.columns if not name.startswith("[")
        )
        for name in extra_columns:
            if not isinstance(name, str) or not name.strip() or name.startswith("["):
                raise ValueError(f"Expected a concrete column name, got {name!r}")
            allowed[name] = None
        return allowed

    def read_xlsx(
        self,
        path: Path,
        *,
        first_data_row: int | None = None,
        date_format: str = "%Y-%m-%d",
        extra_columns: Sequence[str] = (),
    ) -> str:
        """Read a filled template as CSV using the optional excel install extra.

        first_data_row is a one-based Excel row number. For workbooks shipped with
        examples, select the first user-entered row explicitly. date_format uses
        strftime directives and should match the firm's CSV date format.
        """
        if first_data_row is None:
            if self.example_rows:
                raise ValueError(
                    f"This workbook includes examples in rows {self.header_row + 1} "
                    f"through {self.header_row + self.example_rows}. "
                    "Set first_data_row to the first row of your own data."
                )
            first_data_row = self.header_row + 1
        if first_data_row <= self.header_row:
            raise ValueError(
                f"first_data_row must be after header row {self.header_row}"
            )

        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ImportError(
                "Reading XLSX workbooks requires pip install 'addepy[excel]'"
            ) from exc

        workbook = load_workbook(path, read_only=True)
        try:
            if self.sheet_name not in workbook.sheetnames:
                raise ValueError(f"Workbook is missing sheet {self.sheet_name!r}")
            sheet = workbook[self.sheet_name]
            # Some supplier sheets omit or understate the worksheet dimensions.
            sheet.reset_dimensions()
            if self.header_row > 1:
                title = str(sheet["B1"].value or "").split("\n", 1)[0].strip()
                if title.lower().endswith("template") and title != self.title:
                    raise ValueError(
                        f"Workbook title {title!r} differs from the selected template"
                    )

            rows = sheet.iter_rows(min_row=self.header_row)
            header = [str(cell.value or "").strip() for cell in next(rows, ())]
            if not set(header).intersection(self.columns):
                raise ValueError(f"Expected template headers in row {self.header_row}")
            columns = self._xlsx_columns(header, extra_columns)
            data = islice(rows, first_data_row - self.header_row - 1, None)
            return _worksheet_csv(columns, data, date_format)
        finally:
            workbook.close()

    def _xlsx_columns(
        self, header: list[str], extra_columns: Sequence[str]
    ) -> dict[int, str]:
        allowed = self._allowed_columns(extra_columns)
        columns = {}
        for index, name in enumerate(header):
            if not name or name.startswith("["):
                continue
            prompt_slot = index < len(self.columns) and self.columns[index].startswith(
                "["
            )
            if name not in allowed and not prompt_slot:
                raise ValueError(
                    f"Unknown column {name!r} in header row {self.header_row}. "
                    "Declare additional named fields in extra_columns."
                )
            columns[index] = name
        if len(columns) != len(set(columns.values())):
            raise ValueError("Duplicate column names in the workbook header")
        return columns


def _worksheet_csv(columns: dict[int, str], rows: Iterable, date_format: str) -> str:
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(columns.values())
    has_records = False
    for row in rows:
        values = {}
        for index, cell in enumerate(row):
            value = cell.value
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            if index not in columns:
                raise ValueError(f"Enter a column name above cell {cell.coordinate}")
            if cell.data_type in {"f", "e"}:
                raise ValueError(
                    f"Replace the formula or error in {cell.coordinate} with its value"
                )
            if isinstance(value, date):
                value = value.strftime(date_format)
            elif isinstance(value, int) and cell.number_format.strip("0") == "":
                value = str(value).zfill(len(cell.number_format))
            values[index] = value
        if values:
            # Keeping named blank fields matters, e.g. for clearing valuation FX.
            writer.writerow(values.get(index) for index in columns)
            has_records = True
    if not has_records:
        raise ValueError("The template has no data rows")
    return stream.getvalue()


# Keys follow the supplied workbook filenames. Repeated prompts identify places
# for caller-defined columns. Only import types listed by Addepar are mapped.
IMPORT_TEMPLATES: Mapping[str, ImportTemplate] = MappingProxyType({
    "benchmark_associations": ImportTemplate(
        "BENCHMARK_ASSOCIATIONS",
        (
            "Benchmark Association ID", "Order", "Attribute API Field Name", "Attribute Value",
            "Entity ID", "Benchmark ID 1", "Benchmark ID 2", "Benchmark ID 3",
        ),
        title="Benchmark associations import template",
    ),
    "benchmark_proxies": ImportTemplate(
        "BENCHMARK_PROXIES",
        (
            "Entity ID", "Entity Name", "Entity Model Type", "Entity Ownership Type",
            "Benchmark ID", "As Of Date",
        ),
        title="Benchmark proxies import template",
    ),
    "benchmarks": ImportTemplate(
        "BENCHMARKS",
        (
            "Date", "[Enter benchmark name]", "[Enter benchmark name]",
            "[Enter benchmark name]",
        ),
        title="Benchmarks import template",
    ),
    "billable_portfolios_with_payout": ImportTemplate(
        None,
        (
            "Fee Schedule ID", "Entity ID", "Entity Name", "Group ID", "Group Name",
            "Payout Rule ID",
        ),
        sheet_name="billable_portfolios", header_row=1,
    ),
    "billing_fee_adjustments": ImportTemplate(
        "MANUAL_ADJUSTMENTS",
        (
            "Bill ID", "Adjustment Name", "Entity ID", "Entity Name", "Entity Model Type",
            "Adjustment Amount", "Adjustment Percentage", "Fee Type",
        ),
        title="Billing fee adjustments import template",
    ),
    "constituents": ImportTemplate(
        "CONSTITUENTS",
        (
            "Composite Security Entity ID", "Composite Security Name", "Constituent Entity ID",
            "Constituent Name", "Constituent Weight", "Date",
        ),
        title="Constituents import template",
    ),
    "contacts": ImportTemplate(
        "CONTACTS",
        (
            "Contact ID", "First Name", "Last Name", "Portal Login Email", "Entity ID 1",
            "Entity ID 2", "Group ID 1", "Group ID 2", "Team", "View Set", "Advisor Profiles",
            "Title", "Suffix", "Birthday", "Employer", "Occupation", "Address Type",
            "Address Line 1", "Address Line 2", "City", "State/Province", "ZIP/Postal Code",
            "Country", "Email Type", "Email", "Phone Type", "Phone Number",
            "Relationship Type", "Relationship First Name", "Relationship Last Name",
        ),
        title="Contacts import template",
    ),
    "cost_basis": ImportTemplate(
        "COST_BASIS",
        (
            "Direct Owner Entity ID", "Direct Owner Name", "Direct Owner Model Type",
            "Owned Entity ID", "Owned Entity Name", "Owned Entity CUSIP", "Owned Entity ISIN",
            "Owned Entity SEDOL", "Owned Entity Ticker Symbol", "Owned Entity Model Type",
            "Units", "Date", "Purchase Date", "Original Cost Basis", "Adjusted Cost Basis",
            "Currency", "Has Wash Sale",
        ),
        title="Cost basis import template",
    ),
    "delete_transactions": ImportTemplate(
        "DELETE_TRANSACTIONS",
        (
            "Transaction ID", "Vendor ID",
        ),
        title="Delete transactions template",
    ),
    "derivative_underlying_assets": ImportTemplate(
        None,
        (
            "Underlying Entity ID", "Underlying Entity Name", "Underlying Entity Type",
            "Underlying Entity Metric Type", "Currency", "Entity ID", "Entity Name",
            "Benchmark ID", "Benchmark Name", "Other Currency",
        ),
        title="Derivative underlying asset import template",
    ),
    "derivative_underlying_values": ImportTemplate(
        None,
        (
            "Underlying Entity ID", "Underlying Entity Name", "Date", "Value",
        ),
        title="Derivative underlying values import template",
    ),
    "estimated_returns": ImportTemplate(
        "ESTIMATED_RETURNS",
        (
            "Entity ID", "Entity Name", "Entity Model Type", "Entity Ownership Type",
            "Estimated Return", "Date",
        ),
        title="Estimated returns import template",
    ),
    "groups": ImportTemplate(
        "GROUPS",
        (
            "Group ID", "Group Name", "Group Type Key", "Group Display Name",
            "Member Entity ID", "Member Entity Name", "Member Group ID", "Member Group Name",
            "Remove From Group",
        ),
        title="Groups import template",
    ),
    "historical_and_multiple_attributes": ImportTemplate(
        "ATTRIBUTES",
        (
            "Entity ID", "Entity Name", "Entity CUSIP", "Entity ISIN", "Entity SEDOL",
            "Entity Ticker Symbol", "Entity Model Type", "Entity Ownership Type",
            "Direct Owner ID", "Direct Owner Name", "Direct Owner Model Type",
            "Cash Position Name", "Attribute Name", "Attribute Value", "As Of Date", "Weight",
        ),
        title="Historical and multiple attribute values import template",
    ),
    "historical_and_multiple_constituent_attributes": ImportTemplate(
        "CONSTITUENT_ATTRIBUTES",
        (
            "ASM ID", "Attribute Name", "Attribute Value", "As Of Date", "Weight",
        ),
        example_rows=3,
    ),
    "historical_prices": ImportTemplate(
        "HISTORICAL_PRICES",
        (
            "Entity ID", "Entity Name", "Entity CUSIP", "Entity ISIN", "Entity SEDOL",
            "Entity Ticker Symbol", "Entity Model Type", "Price", "Date", "Principal Factor",
            "Comment",
        ),
        title="Historical prices import template",
    ),
    "investments": ImportTemplate(
        "MANAGE_INVESTMENTS",
        (
            "Entity ID", "Entity Name", "Entity Model Type", "Entity CUSIP", "Entity ISIN",
            "Entity SEDOL", "Entity Ticker Symbol", "Entity Ownership Type", "Currency",
            "Option Type", "Strike Price", "Underlying Asset Entity ID", "Underlying Type",
            "Bond Type", "[Enter attribute name]", "[Enter attribute name]",
            "[Enter attribute name]",
        ),
        title="Investments import template",
    ),
    "ownership": ImportTemplate(
        "MANAGE_OWNERSHIP",
        (
            "Direct Owner Entity ID", "Direct Owner Name", "Direct Owner Model Type",
            "Owned Entity ID", "Owned Entity Name", "Owned Entity Model Type",
            "Inception Date", "% Ownership",
        ),
        title="Ownership import template",
    ),
    "report_access": ImportTemplate(
        None,
        (
            "Report ID", "Report Access", "Team IDs",
        ),
        sheet_name="Sample", header_row=1,
        example_rows=5,
    ),
    "static_attributes": ImportTemplate(
        "ATTRIBUTES",
        (
            "Entity ID", "Entity Name", "Entity CUSIP", "Entity ISIN", "Entity SEDOL",
            "Entity Ticker Symbol", "Entity Model Type", "Entity Ownership Type",
            "Direct Owner ID", "Direct Owner Name", "Direct Owner Model Type",
            "Cash Position Name", "[Enter attribute name]", "[Enter attribute name]",
            "[Enter attribute name]",
        ),
        title="Static attribute values import template",
    ),
    "static_constituent_attributes": ImportTemplate(
        "CONSTITUENT_ATTRIBUTES",
        (
            "ASM ID", "Asset Class", "Sub Asset Class", "[Enter attribute name 3]",
        ),
        example_rows=1,
    ),
    "summary_data": ImportTemplate(
        "SUMMARY_DATA",
        (
            "Summary Data Attribute Name", "Value", "Currency", "Exclude from Attribute",
            "Start Date", "End Date", "Entity ID", "Entity Name", "Entity CUSIP",
            "Entity ISIN", "Entity SEDOL", "Entity Ticker Symbol", "Entity Model Type",
            "Entity Ownership Type", "Direct Owner Entity ID or Portfolio Entity ID",
            "Direct Owner Name or Portfolio Entity Name", "Portfolio Group ID",
            "Portfolio Group Name", "Grouping Attribute Name 1", "Grouping Attribute Value 1",
            "Grouping Attribute Name 2", "Grouping Attribute Value 2",
        ),
        title="Summary data import template",
    ),
    "target_allocations": ImportTemplate(
        "TARGET_ALLOCATIONS",
        (
            "Model Name", "Model ID", "Allocation Name", "Description", "Attribute Name",
            "Attribute Level", "Attribute Value", "Target", "Min", "Max", "Entity ID",
            "Entity Name", "Group ID", "Group Name", "Entity Model Type",
        ),
        title="Target allocations import template",
    ),
    "total_outstanding_shares": ImportTemplate(
        "TOTAL_OUTSTANDING_SHARES",
        (
            "Entity ID", "Entity Name", "Date", "Total Outstanding Shares",
        ),
        title="Total outstanding shares import template",
    ),
    "transactions": ImportTemplate(
        "TRANSACTIONS",
        (
            "Direct Owner Entity ID", "Direct Owner Name", "Direct Owner Model Type",
            "Asset Entity ID", "Asset Name", "Asset Model Type", "Asset CUSIP", "Asset ISIN",
            "Asset SEDOL", "Asset Ticker Symbol", "Asset Ownership Type", "Type", "Trade Date",
            "Value", "Units", "Currency", "Paid to (from) Cash Position Name",
            "Paid to (from) Cash Direct Owner Entity ID",
            "Paid to (from) Cash Direct Owner Entity Name", "[Enter distribution type 1]",
            "[Enter distribution type 2]", "Contribution Generic", "Contribution Investment",
            "Contribution Management Fee", "Contribution Expense", "Contribution Total",
            "Affects Adjusted Value", "Affects Cost Basis/Paid-In Capital",
            "Affects Unfunded Commitments", "Recallable Amount (Does Not Affect Paid-In)",
            "Recallable Amount (Affects Paid-In)", "Excluded from Adjusted Value",
            "Cash Offset", "Removed Entity ID", "Removed Units or Received Value",
            "Secondary Currency", "Secondary Paid to (from) Cash Position Name",
            "Secondary Paid to (from) Cash Direct Owner Entity ID", "Principal Payment Amount",
            "Interest Payment Amount", "Accrued Income", "Ex-Dividend Date", "Total Fees",
            "[Enter transaction fee type 1]", "[Enter transaction fee type 2]",
            "Settlement Date", "Posted Date", "Calculation Date", "Transaction Order",
            "Description", "Comment", "Target FX Value", "FX Currency", "Custom FX Rate",
            "Tag 1", "Tag 2", "Vendor ID", "Cancellation", "Cash Position ID",
            "Other Cash Position ID",
        ),
        title="Transactions import template",
    ),
    "valuations_and_snapshots_with_custom_fx": ImportTemplate(
        "POSITION_VALUATIONS",
        (
            "Direct Owner Entity ID", "Direct Owner Name", "Direct Owner Model Type",
            "Asset Entity ID", "Asset Name", "Asset Model Type", "Asset CUSIP", "Asset ISIN",
            "Asset SEDOL", "Asset Ticker Symbol", "Asset Ownership Type", "Trade Date",
            "Value", "Units", "Accrued Income", "Cost Basis", "Principal Factor",
            "Cash Position Name", "Currency", "Comment", "Is Estimate", "FX Currency",
            "Custom FX Rate", "Target FX Value", "Target FX Accrued Income",
        ),
        title="Valuations and snapshots import template",
    ),
    "values_and_flows": ImportTemplate(
        "VALUES_AND_FLOWS",
        (
            "Account Entity ID", "Account Name", "Account Number", "Cutover Date",
            "Value Difference Threshold", "Attribute Name", "Attribute Value",
        ),
        title="Values and flows import template",
    ),
})
