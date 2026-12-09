# Import templates

The SDK includes the column layouts from 27 Addepar workbooks. Select a layout
by its lowercase filename without the `.xlsx` extension. Each template exposes
its ordered `columns`, worksheet name, header row and documented API
`import_type`. To list them locally, run the following code.

```python
from addepy.import_templates import IMPORT_TEMPLATES

for name, template in IMPORT_TEMPLATES.items():
    print(name, template.import_type, template.columns)
```

## Import records

Pass an iterable of dictionaries and the corresponding template to the Import
Tool. This example uses the billing fee adjustments workbook, which maps to
`MANUAL_ADJUSTMENTS`. The default dry run returns Addepar's validation results.

```python
from addepy.import_templates import IMPORT_TEMPLATES

adjustments = IMPORT_TEMPLATES["billing_fee_adjustments"]
rows = [{"Bill ID": "12345", "Adjustment Amount": "-25.00", "Adjustment Name": "Credit"}]
result = client.admin.import_tool.execute_import(rows, adjustments)
print(result["digests"], result["warnings"], result["errors"])
```

For firm-specific attributes, benchmark names or additional numbered columns,
declare their actual headings with `extra_columns`. The record builder writes
the union of the supplied keys in workbook order, followed by your additional
columns. Use string values for identifiers with leading zeros. Addepar validates
the required field combinations and values for each import.

```python
attributes = IMPORT_TEMPLATES["static_attributes"]
csv_text = attributes.to_csv(
    [{"Entity ID": "12345", "Investment Region": "North America"}],
    extra_columns=["Investment Region"],
)
job_id = client.admin.import_tool.create_import(csv_text, attributes)
```

## Import a filled Excel workbook

Install `pip install 'addepy[excel]'`. Keep the template's worksheet name and
header row. Pass a `Path` and its template to submit the filled sheet as CSV.
For dates stored as Excel dates, the default CSV format is `YYYY-MM-DD`.

```python
from pathlib import Path

prices = IMPORT_TEMPLATES["historical_prices"]
job_id = client.admin.import_tool.create_import(Path("December prices.xlsx"), prices)
```

To select the firm's date format, declare additional headings, or choose the
first row of data, call `read_xlsx` to prepare the CSV before submitting. The
two constituent attribute workbooks and the report access workbook contain
sample records. For these three layouts, specify the first row of your own
data. In this example the header is on row 3 and Addepar's samples occupy rows
4 through 6.

```python
constituents = IMPORT_TEMPLATES["historical_and_multiple_constituent_attributes"]
csv_text = constituents.read_xlsx(
    Path("December constituent attributes.xlsx"),
    first_data_row=7,
    date_format="%m-%d-%Y",
)
result = client.admin.import_tool.execute_import(csv_text, constituents)
```

Workbook conversion skips instructional rows and empty records. It preserves
named columns with blank cells. This matters for valuation imports, where
keeping empty FX columns clears existing FX values and removing those columns
preserves the values. Replace bracketed header prompts above populated cells
with real names. The SDK recognizes these names in the original prompt positions.
For additional or relocated custom headings, pass their names in `extra_columns`
to `read_xlsx`. Paste formulas as values before conversion and use Excel text
cells for identifiers whose exact representation matters.

The 23 API-mapped layouts cover all 21 documented import types. The catalog
also supports local CSV preparation for `billable_portfolios_with_payout`,
`derivative_underlying_assets`, `derivative_underlying_values`, and `report_access`.
Their `import_type` is `None` because Addepar's Import Tool guide omits an API
type for these four layouts. The API uses plain-text CSV, with POST for imports
and DELETE for transaction deletion. [Addepar Import Tool guide](https://developers.addepar.com/docs/import-tool)
