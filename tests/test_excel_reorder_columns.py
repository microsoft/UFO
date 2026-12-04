import pytest

win32com = pytest.importorskip("win32com.client")

from ufo.automator.app_apis.excel.excelclient import ExcelWinCOMReceiver, ReorderColumnsCommand


def test_reorder_preserves_excel_formulas_and_unheaded_columns():
    import pywintypes

    try:
        excel = win32com.DispatchEx("Excel.Application")
    except pywintypes.com_error:
        pytest.skip("Excel desktop is required")
    try:
        excel.DisplayAlerts = False
        book = excel.Workbooks.Add()
        sheet = book.Worksheets(1)
        sheet.Name = "Items"
        sheet.Range("A1").Value = "Quantity"
        sheet.Range("A2").Value = 3
        sheet.Range("B2").Value = "Unheaded column"
        sheet.Range("C1").Value = "Total"
        sheet.Range("C2").Formula = "=A2*10"
        sheet.Range("C2").NumberFormat = "0.000"
        sheet.Range("C125").Value = "Last item"
        sheet.Range("D1").Value = "Notes"
        sheet.Range("D2").Value = "Keep this column"
        summary = book.Worksheets.Add()
        summary.Range("A1").Formula = "=Items!C2"
        receiver = object.__new__(ExcelWinCOMReceiver)
        receiver.com_object = book
        ReorderColumnsCommand(receiver, {"sheet_name": "Items", "desired_order": ["Total", "Quantity"]}).execute()

        assert sheet.Range("A1").Value == "Total"
        assert sheet.Range("B2").Value == "Unheaded column"
        assert sheet.Range("C1").Value == "Quantity"
        assert sheet.Range("D2").Value == "Keep this column"
        assert sheet.Range("A2").HasFormula
        assert sheet.Range("A2").NumberFormat == "0.000"
        sheet.Range("C2").Value = 7
        assert sheet.Range("A2").Value == 70
        assert summary.Range("A1").Value == 70
        assert sheet.Range("A125").Value == "Last item"
    finally:
        excel.Quit()
