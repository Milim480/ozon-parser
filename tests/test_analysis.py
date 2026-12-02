import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd
from openpyxl import load_workbook

from utils.analysis import analyze, prepare, read_products


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "products.csv"


class AnalysisTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "output"

    def source(self, text):
        path = self.root / "source.csv"
        path.write_text(text, encoding="utf-8-sig")
        return path

    def test_quality_types_and_price_summary(self):
        report = analyze(EXAMPLE, self.out)
        self.assertEqual(report, json.loads((self.out / "quality.json").read_text()))
        self.assertEqual((report["input_rows"], report["unique_rows"], report["output_rows"]), (5, 4, 4))
        self.assertEqual(report["invalid_input"]["price"], 1)
        self.assertEqual(report["invalid_input"]["rating"], 1)
        self.assertEqual(report["current_price_above_old"], 1)
        table = pd.read_csv(self.out / "cleaned.csv")
        self.assertEqual(table["price"].dropna().tolist(), [240, 350, 1199.5])
        self.assertAlmostEqual(table.loc[2, "price_change_rub"], -300.5)
        stats = pd.read_csv(self.out / "statistics.csv").set_index("field")
        self.assertEqual(stats.loc["price", "count"], 3)
        self.assertEqual(stats.loc["price", "50%"], 350)
        grouped = pd.read_csv(self.out / "groups.csv").set_index(["field", "value"])
        self.assertEqual(grouped.loc[("category", "Канцелярия"), "products"], 3)
        self.assertEqual(grouped.loc[("category", "Канцелярия"), "median_price"], 295)
        book = load_workbook(self.out / "products.xlsx", read_only=True)
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ["cleaned", "statistics", "groups"])
        self.assertEqual(book["cleaned"]["B4"].value, 1199.5)
        self.assertIsNone(book["cleaned"]["B5"].value)

    def test_legacy_csv_filters_and_arbitrary_characteristic(self):
        source = self.source(" Title ;PRICE;material;rating\n x   y ;1\u202f250,50 ₽;бумага;4,2\nz;300 ₽;металл;3\n")
        report = analyze(source, self.out, min_rating=4, min_price=300, max_price=2000,
                         sort_by="title", descending=True, group_by=["material"])
        self.assertEqual(report["filtered_out"], 1)
        self.assertIn("old_price", report["missing_columns"])
        table = pd.read_csv(self.out / "cleaned.csv")
        self.assertEqual(table.loc[0,"title"], "x y")
        self.assertEqual(table.loc[0,"price"], 1250.5)
        self.assertEqual(pd.read_csv(self.out / "groups.csv").loc[0,"value"], "бумага")

    def test_latest_observation_and_unknown_identity(self):
        raw = pd.DataFrame({"url": ["https://ozon.ru/product/a-45/?q=1", "/product/45/", "/product/45/", "", ""],
                            "parsed_at": ["2025-12-30", "2025-01-02", "?", "", ""],
                            "price": ["100","10","1","0","12–16"]}, dtype="string")
        table, quality = prepare(raw)
        self.assertEqual(quality["duplicates_removed"], 2)
        self.assertEqual(table["price"].dropna().tolist(), [100, 0])
        self.assertEqual(quality["rows_without_url"], 2)
        self.assertEqual(quality["invalid_input"]["parsed_at"], 1)
        self.assertEqual(quality["invalid_input"]["price"], 1)

    def test_empty_filter_and_empty_file_with_header(self):
        for i, path in enumerate([EXAMPLE, self.source("url,price\n")]):
            out = self.root / str(i)
            report = analyze(path, out, min_price=5000)
            self.assertEqual(report["output_rows"], 0)
            self.assertTrue(pd.read_csv(out / "cleaned.csv").empty)
            self.assertEqual(pd.read_csv(out / "statistics.csv").loc[0, "count"], 0)

    def test_bad_input_and_existing_files_survive(self):
        for invalid in ("", "price,stock\n12,1", " Title ,title\nx,y", "title,price\na,1,2\n"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                analyze(self.source(invalid), self.out)
            self.assertFalse(self.out.exists())
        with self.assertRaisesRegex(ValueError, "material"):
            analyze(EXAMPLE, self.out, group_by=["material"])
        self.out.mkdir()
        (self.out / "keep").write_text("keep")
        with self.assertRaises(ValueError):
            analyze(EXAMPLE, self.out)
        self.assertEqual((self.out / "keep").read_text(), "keep")

    def test_category_sort_and_safe_spreadsheet_text(self):
        path = self.source("title,price,category\n=1+2,12,A\n@demo,34,a\nother,80,B\n")
        analyze(path, self.out, category="a", descending=True)
        rows = pd.read_csv(self.out / "cleaned.csv")
        self.assertEqual(rows["price"].tolist(), [34, 12])
        self.assertEqual(rows["title"].tolist(), ["'@demo", "'=1+2"])
        book = load_workbook(self.out / "products.xlsx", read_only=True)
        self.addCleanup(book.close)
        self.assertEqual(book["cleaned"]["A3"].data_type, "s")


if __name__ == "__main__":
    unittest.main()
