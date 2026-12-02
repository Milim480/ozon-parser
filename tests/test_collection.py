from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import pandas as pd

from utils.collectors import CollectionBlocked, collect_feed
from utils.storage import save_to_csv
from utils.analysis import prepare, read_products


class CollectionTest(unittest.TestCase):
    def driver(self, html, title="Каталог"):
        driver = Mock()
        driver.page_source = html
        driver.current_url = "https://example.invalid/"
        driver.title = title
        driver.find_elements.return_value = []
        return driver

    def test_local_card_through_old_csv_and_analysis(self):
        card = '<div data-index="1"><div><div><span>1 099,50 ₽</span><span>1 500 ₽</span><span>−27%</span></div></div><a href="/product/desk-123/?from=feed">Ссылка</a><span>Синтетический стол</span><span>4.5</span><span>10 отзывов</span></div>'
        with patch("utils.collectors.scroll_down") as scroll:
            products = collect_feed(self.driver(card), target=1)
            scroll.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "raw.csv"
            save_to_csv(products, str(path))
            table, quality = prepare(read_products(path))
        row = table.iloc[0]
        self.assertEqual(quality["missing_columns"], [])
        self.assertEqual((row["price"], row["old_price"], row["discount"]), (1099.5, 1500, 27))
        self.assertEqual((row["title"], row["reviews"], row["round"]), ("Синтетический стол", 10, 1))
        self.assertTrue(pd.notna(row["parsed_at"]))

    def test_access_restriction_stops_before_scrolling(self):
        with patch("utils.collectors.scroll_down") as scroll:
            with self.assertRaises(CollectionBlocked):
                collect_feed(self.driver("", title="Доступ ограничен"), target=1)
            scroll.assert_not_called()

    def test_startup_waits_before_inspecting_page(self):
        url = "https://example.invalid/"
        driver = self.driver("", title="Доступ ограничен")
        timeline = Mock()
        timeline.attach_mock(driver.get, "navigate")
        timeline.attach_mock(driver.find_elements, "inspect")
        with (
            patch("utils.browser.init_webdriver", return_value=driver),
            patch("builtins.input", side_effect=[url, "1", "fixture"]),
            patch("time.sleep") as wait,
            patch("utils.collectors.collect_feed") as collect,
        ):
            timeline.attach_mock(wait, "wait")
            runpy.run_path(str(Path(__file__).resolve().parents[1] / "main.py"))
        self.assertEqual(timeline.mock_calls[:2], [call.navigate(url), call.wait(10)])
        driver.find_elements.assert_called()
        collect.assert_not_called()
        driver.quit.assert_called_once_with()
