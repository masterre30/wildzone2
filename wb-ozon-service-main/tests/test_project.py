import csv
import json
import unittest
from datetime import date
from io import BytesIO, StringIO
from unittest.mock import patch

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from analyst_2 import average_weekly_buyouts, calculate_metrics
from filter import ROOT, marketplace_csv, normalize_sources, read_sources
from streamlit_app import DEMO_CASES, calculate_dashboard, display_frame, excel_report, summarize


class ProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = read_sources()
        cls.rows, cls.catalog, cls.thresholds = normalize_sources(*cls.sources)
        cls.daily, cls.alerts = calculate_dashboard(cls.rows, cls.thresholds)

    def test_demo_totals_and_alerts(self):
        self.assertEqual(len(self.rows), 480)
        self.assertEqual(self.daily["revenue_rub"].sum(), 11_345_011)
        self.assertEqual(self.alerts["rule"].value_counts().to_dict(), {
            "low_stock": 330, "orders_drop": 73, "high_return_rate": 15,
            "price_index_high": 14, "out_of_stock": 6,
        })

    def test_duplicate_daily_row(self):
        wb = self.sources[0].decode("utf-8-sig")
        repeated = (wb.rstrip() + "\n" + wb.splitlines()[1] + "\n").encode()
        with self.assertRaisesRegex(ValueError, "Повторяющаяся запись"):
            normalize_sources(repeated, *self.sources[1:])
        with self.assertRaisesRegex(ValueError, "Повторяющаяся запись"):
            calculate_metrics([self.rows[0], self.rows[0]], self.thresholds)

    def test_catalog_requires_unique_skus(self):
        catalog = json.loads(self.sources[2])
        catalog["products"][1]["sku"] = catalog["products"][0]["sku"]
        with self.assertRaisesRegex(ValueError, "повторяющийся SKU"):
            normalize_sources(*self.sources[:2], json.dumps(catalog).encode())

    def test_invalid_stock(self):
        wb = self.sources[0].decode("utf-8-sig")
        lines = wb.splitlines()
        fields = lines[1].split(";")
        fields[lines[0].split(";").index("Остаток_склад_шт")] = "-1"
        lines[1] = ";".join(fields)
        with self.assertRaisesRegex(ValueError, "stock_qty"):
            normalize_sources("\n".join(lines).encode(), *self.sources[1:])

    def test_week_requires_all_calendar_days(self):
        self.assertIsNone(average_weekly_buyouts({date(2026, 12, 9): {"bought_qty": 5}}, date(2026, 12, 9)))

    def test_combined_stock_uses_combined_demand(self):
        summary = summarize(self.daily, per_marketplace=False).set_index("sku")
        last_day = self.daily[self.daily["date"].eq("2026-12-09")]
        sku = last_day[last_day["sku"].eq("SKU-104")]
        expected = sku["stock"].sum() / sku["avg_daily_buyouts_7d"].sum()
        self.assertAlmostEqual(summary.loc["SKU-104", "stock_days"], expected)

    def test_excel_and_csv_exports(self):
        workbook = load_workbook(BytesIO(excel_report(
            display_frame(summarize(self.daily, True)), display_frame(self.daily),
            display_frame(self.alerts),
        )), read_only=True)
        self.assertEqual([workbook[name].max_row for name in workbook.sheetnames], [17, 481, 439])
        self.assertEqual(workbook["Данные по дням"]["A2"].value.date(), date(2026, 11, 10))
        unsafe_title = {**self.rows[0], "product_name": " =1+1"}
        csv_export = marketplace_csv([unsafe_title]).decode("utf-8-sig")
        record = next(csv.DictReader(StringIO(csv_export)))
        self.assertEqual(record["product_name"], "' =1+1")

    def test_streamlit_demo_cases(self):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.radio(key="view").value, "Обзор")
        self.assertEqual(len(app.metric), 4)
        next(button for button in app.button if button.label == "Все аномалии").click().run()
        self.assertEqual(app.radio(key="view").value, "Аномалии")
        self.assertIn("438", app.subheader[0].value)
        for case, rule in zip(DEMO_CASES, (
            "Падение заказов", "Индекс цен выше коридора", "Высокая доля возвратов", "Нулевой остаток",
        )):
            app.selectbox(key="demo").select(case).run()
            self.assertFalse(app.exception)
            self.assertIn(rule, app.dataframe[0].value["Аномалия"].tolist())
        next(button for button in app.button if button.label == "Сбросить фильтры").click().run()
        self.assertIsNone(app.selectbox(key="demo").value)

    def test_search_filters_platform_and_exports_remain_available(self):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
        app.radio(key="marketplace").set_value("Ozon").run()
        app.text_input(key="search").set_value("sku-102").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.dataframe[0].value["SKU"].tolist(), ["SKU-102"])
        self.assertEqual(app.dataframe[0].value["Площадка"].tolist(), ["Ozon"])
        app.radio(key="view").set_value("Отчёты").run()
        self.assertEqual(len(app.get("download_button")), 3)
        self.assertEqual(len(app.dataframe[0].value), 30)
        app.text_input(key="search").set_value("несуществующий товар").run()
        self.assertFalse(app.exception)
        self.assertTrue(app.info)

    def test_missing_local_files_leave_upload_available(self):
        with patch("streamlit_app.read_sources", side_effect=ValueError("Выгрузки отсутствуют")):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertIn("Выгрузки отсутствуют", app.error[0].value)
        self.assertEqual(len(app.get("file_uploader")), 3)


if __name__ == "__main__":
    unittest.main()
