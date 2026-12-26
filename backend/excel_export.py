"""The entries of a book as an Excel file (GET /api/reports/export.xlsx): one sheet, one row per entry.

A cell with text is always text: what a person wrote is never run as a formula, whatever it starts with. A family's file
names no account: which account a member paid from is theirs alone.
"""
import io
import re
from typing import Any, Dict, List, Optional

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from notification_service import translate

MAX_ROWS = 10_000
_DATE_FORMAT, _AMOUNT_FORMAT = "yyyy-mm-dd", "#,##0.00"
_FIRST_YEAR = 1900  # Excel has no earlier dates
# What the file's XML can't hold: control characters other than tab and line breaks, and the two "not a character" ones.
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_FORMULA_STARTS = ("=", "+", "-", "@")
_WIDTHS = {"date": 12, "type": 10, "main_category": 24, "category": 24, "description": 40, "amount": 16, "currency": 10,
           "account": 22, "added_by": 18, "for": 24}


def entries_workbook(entries: List[Dict[str, Any]], language: str, *, accounts: Optional[Dict[str, str]] = None,
                     names: Optional[Dict[str, str]] = None, for_whom: Optional[Dict[str, List[str]]] = None) -> io.BytesIO:
    """The file, its rows in the order of `entries` (documents of sql.transactions). A personal book gives `accounts`,
    {account id: name}; a family's gives `names`, {member id: name}, and `for_whom`, {entry id: member ids}.
    Blocking: run it in a thread."""
    family = accounts is None
    columns = ["date", "type", "main_category", "category", "description", "amount", "currency",
               *(("added_by", "for") if family else ("account",))]
    words = {key: translate(f"export_{key}", language) for key in ("inflow", "outflow", "move_in", "move_out", "whole_family")}

    book = Workbook(write_only=True)
    sheet = book.create_sheet(_sheet_name(translate("export_sheet", language)))
    # In write-only mode everything that stands before the rows in the file has to be set before the first one.
    sheet.freeze_panes = "A2"
    for i, key in enumerate(columns, start=1):
        sheet.column_dimensions[get_column_letter(i)].width = _WIDTHS[key]

    def text(value: Optional[str], bold: bool = False) -> Optional[WriteOnlyCell]:
        value = _NOT_XML.sub("", value or "")
        if not value:
            return None
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = "s"  # openpyxl takes "=..." for a formula and "#N/A" for an error
        if value.startswith(_FORMULA_STARTS):
            cell.quotePrefix = True  # and it stays text when the person edits the cell in Excel
        if bold:
            cell.font = Font(bold=True)
        return cell

    def number(value: Any, number_format: str) -> WriteOnlyCell:
        cell = WriteOnlyCell(sheet, value=value)
        cell.number_format = number_format
        return cell

    def category(entry: Dict[str, Any], key: str) -> str:
        return (language == "my" and entry.get(f"{key}_my")) or entry[key]

    sheet.append([text(translate(f"export_{key}", language), bold=True) for key in columns])
    for e in entries:
        day = e["date"].date()
        row = [
            number(day, _DATE_FORMAT) if day.year >= _FIRST_YEAR else text(day.isoformat()),
            text(words[("move_in" if e["type"] == "inflow" else "move_out") if e.get("move_id") else e["type"]]),
            text(category(e, "main_category")),
            text(category(e, "sub_category")),
            text(e.get("description")),
            number(e["amount"], _AMOUNT_FORMAT),
            text(e["currency"].upper()),
        ]
        if family:
            whom = [names[m] for m in for_whom.get(e["_id"], []) if m in names]
            row += [text(names.get(e.get("added_by_member_id"))), text(", ".join(whom) or words["whole_family"])]
        else:
            row.append(text(accounts.get(e.get("account_id"))))
        sheet.append(row)
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(entries) + 1}"

    file = io.BytesIO()
    book.save(file)
    file.seek(0)
    return file


def _sheet_name(name: str) -> str:
    """The name as Excel takes it (an admin can change the text): at most 31 characters, none of []:*?/\\."""
    return re.sub(r"[\[\]:*?/\\]", " ", _NOT_XML.sub("", name))[:31].strip(" '") or "Entries"
