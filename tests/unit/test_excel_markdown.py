# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.

from importlib.util import find_spec
from unittest import TestCase, skipUnless
from unittest.mock import Mock

requires_tabulate = skipUnless(find_spec("tabulate"), "DataFrame.to_markdown requires tabulate")


def render(values):
    from ufo.automator.app_apis.excel.excelclient import ExcelWinCOMReceiver

    # Skip the COM constructor so the test does not need a running Excel instance.
    receiver = ExcelWinCOMReceiver.__new__(ExcelWinCOMReceiver)
    receiver.com_object = Mock()
    receiver.com_object.Sheets.return_value.UsedRange.Value = values
    return receiver.table2markdown("Orders")


def cells(line):
    return [cell.strip() for cell in line.strip("|").split("|")]


class TestExcelMarkdown(TestCase):
    @requires_tabulate
    def test_prices_and_rates_retain_fractional_digits(self):
        table = render(
            (
                ("Item", "Price", "Rate"),
                ("A", 101.75, 0.05),
                ("B", 88.5, 0.4),
                ("Credit", -12345.6789, 0.000123456789),
            )
        )

        self.assertEqual(
            [cells(line) for line in table.splitlines()[2:]],
            [
                ["A", "101.75", "0.05"],
                ["B", "88.5", "0.4"],
                ["Credit", "-12345.6789", "0.000123456789"],
            ],
        )

    def test_single_cell_uses_the_same_number_format(self):
        self.assertEqual(cells(render(-0.125).splitlines()[-1]), ["-0.125"])

    def test_whole_numbers_and_booleans_keep_their_display(self):
        for value, expected in ((42, "42"), (42.0, "42"), (True, "1"), (False, "0")):
            with self.subTest(value=value):
                self.assertEqual(cells(render(value).splitlines()[-1]), [expected])

    @requires_tabulate
    def test_blank_cells_and_text_identifiers_keep_their_meaning(self):
        table = render(
            (
                ("SKU", "Quantity", "Rate", "In stock"),
                ("00042", 3.0, None, True),
                (None, None, None, None),
                ("00104", 0, 0.375, False),
            )
        )

        self.assertEqual(
            [cells(line) for line in table.splitlines()[2:]],
            [["00042", "3", "", "1"], ["00104", "0", "0.375", "0"]],
        )
