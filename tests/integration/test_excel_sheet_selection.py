# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

import pytest


@pytest.fixture(scope="module")
def excel():
    win32 = pytest.importorskip("win32com.client")
    import pywintypes
    from ufo.automator.app_apis.excel.excelclient import ExcelWinCOMReceiver

    try:
        app = win32.DispatchEx("Excel.Application")
    except pywintypes.com_error:
        pytest.skip("Requires desktop Excel")

    try:
        book = app.Workbooks.Add(-4167)  # xlWBATWorksheet: start with one sheet
        book.Sheets.Add()
        first = book.Sheets(1)
        second = book.Sheets(2)
        first.Cells(1, 1).Value = "first"
        second.Name = "Prices"
        second.Cells(1, 1).Value = "second"
        receiver = ExcelWinCOMReceiver.__new__(ExcelWinCOMReceiver)
        receiver.com_object = book
        try:
            yield receiver
        finally:
            receiver.com_object = None
            del first, second
            book.Close(False)
            del book
    finally:
        app.Quit()


@pytest.mark.parametrize("sheet", [2, "Prices", "prices"])
def test_read_uses_requested_sheet(excel, sheet):
    book = excel.com_object
    book.Sheets(1).Activate()
    assert excel.get_range_values(1, 1, 1) == [["first"]]
    assert excel.get_range_values(sheet, 1, 1) == [["second"]]


@pytest.mark.parametrize("sheet", [2, "Prices", "prices"])
def test_select_uses_requested_sheet(excel, sheet):
    book = excel.com_object
    book.Sheets(1).Activate()
    excel.select_table_range(sheet, 1, 1, 1, 2)
    assert book.Application.Selection.Parent.Name == "Prices"
    assert book.Application.Selection.Address == "$A$1:$B$1"


@pytest.mark.parametrize("sheet", ["Pricse", 3])
def test_missing_sheet_does_not_fall_back_to_first(excel, sheet):
    excel.com_object.Sheets(1).Activate()
    with pytest.raises(RuntimeError, match=str(sheet)):
        excel.get_range_values(sheet, 1, 1)
    with pytest.raises(RuntimeError, match=str(sheet)):
        excel.select_table_range(sheet, 1, 1, 1, 2)
