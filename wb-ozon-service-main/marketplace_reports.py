"""Чтение выгрузок и приведение их к общей схеме."""

import csv
import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Mapping, TextIO


NUMERIC_FIELDS = (
    "ordered_qty", "bought_qty", "sale_price", "competitor_price",
    "commission_rub", "logistics_rub", "cost_price",
)
REPORT_PATTERNS = ("wb_sales_export*.csv", "ozon_sales_export*.csv", "catalog_and_thresholds*.json")
REPORT_KEY_FIELDS = ("date", "marketplace", "sku")
COUNT_FIELDS = ("ordered_qty", "bought_qty", "returned_qty", "stock_qty")
WB_COLUMNS = {
    "date": "Дата",
    "source_sku": "Артикул_WB",
    "ordered_qty": "Заказано_шт",
    "bought_qty": "Выкуплено_шт",
    "returned_qty": "Возвраты_шт",
    "stock_qty": "Остаток_склад_шт",
    "sale_price": "Цена_со_скидкой_руб",
    "competitor_price": "Цена_конкурента_руб",
    "commission": "Комиссия_МП_проц",
    "logistics_rub": "Логистика_итого_руб",
}
OZON_COLUMNS = {
    "date": "report_date",
    "source_sku": "ozon_sku",
    "ordered_qty": "orders_cnt",
    "bought_qty": "delivered_cnt",
    "returned_qty": "returned_cnt",
    "stock_qty": "stock_balance",
    "sale_price": "seller_price",
    "competitor_price": "market_benchmark_price",
    "commission": "commission_rub",
    "logistics_rub": "logistics_rub",
}


def find_reports(folder: Path) -> tuple[Path, ...]:
    reports = []
    for pattern in REPORT_PATTERNS:
        matches = [path for path in folder.glob(pattern) if path.is_file()]
        if not matches:
            raise ValueError(f"В папке {folder} нет файла {pattern}")
        if len(matches) > 1:
            raise ValueError(f"В папке {folder} несколько файлов {pattern}. Оставьте одну выгрузку.")
        reports.append(matches[0])
    return tuple(reports)


def read_number(row: Mapping, field: str):
    raw = row[field]
    if isinstance(raw, bool):
        raise ValueError(f"{field} must be a number")
    is_competitor_price = field == "competitor_price"
    if is_competitor_price and raw in (None, ""):
        return None
    value = float(raw)
    if is_competitor_price and math.isnan(value):
        return None
    if not math.isfinite(value):
        raise ValueError(f"{field} must be finite")
    if field in COUNT_FIELDS:
        if value < 0 or not value.is_integer():
            raise ValueError(f"{field} must be a nonnegative integer")
        return int(value)
    if field in ("sale_price", "competitor_price", "cost_price") and value < 0:
        raise ValueError(f"{field} must be nonnegative")
    return value


def _read_marketplace(
    source: TextIO, marketplace: str, products: Mapping,
) -> list[dict]:
    is_wb = marketplace == "WB"
    columns = WB_COLUMNS if is_wb else OZON_COLUMNS
    reader = csv.DictReader(source, delimiter=";" if is_wb else ",", strict=True)
    headers = reader.fieldnames or []
    if len(set(headers)) != len(headers):
        raise ValueError(f"{marketplace}: duplicate CSV column names")
    missing = set(columns.values()).difference(headers)
    if missing:
        raise ValueError(f"{marketplace}: missing CSV columns: {', '.join(sorted(missing))}")

    rows = []
    for raw in reader:
        try:
            row = {field: raw[column] for field, column in columns.items()}
            if None in raw or any(value is None for value in row.values()):
                raise ValueError("unexpected number of fields")
            source_sku = "".join(row.pop("source_sku").split())
            if source_sku not in products:
                raise ValueError(f"SKU {source_sku!r} is missing from the catalog")
            product = products[source_sku]
            date_text = row["date"].strip()
            day = datetime.strptime(date_text, "%d.%m.%Y").date() if is_wb else date.fromisoformat(date_text)
            row["date"] = day.isoformat()
            row["marketplace"] = marketplace
            row["sku"] = product["sku"].strip()
            row["cost_price"] = product["cost_price"]
            row["commission_rub"] = row.pop("commission")
            for field in NUMERIC_FIELDS:
                row[field] = read_number(row, field)
            if is_wb:
                revenue = row["bought_qty"] * row["sale_price"]
                row["commission_rub"] = revenue * row["commission_rub"] / 100
                if not math.isfinite(row["commission_rub"]):
                    raise ValueError("commission_rub must be finite")
            for field in ("returned_qty", "stock_qty"):
                row[field] = read_number(row, field)
            rows.append(row)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{marketplace} CSV line {reader.line_num}: {error}") from error
    return rows


def load_marketplace_reports(
    wb_csv: TextIO, ozon_csv: TextIO, catalog_json: TextIO,
) -> tuple[list[dict], dict]:
    """Возвращает общие строки и словарь default_thresholds из JSON.

    Откройте исходные файлы с кодировкой utf-8-sig. В выгрузке Ozon
    delivered_cnt соответствует выкупам. Возвраты и остатки передаются
    в общей таблице для расчётов второго аналитика.
    """
    return normalize_reports(wb_csv, ozon_csv, json.load(catalog_json))


def normalize_reports(
    wb_csv: TextIO, ozon_csv: TextIO, catalog: Mapping,
) -> tuple[list[dict], dict]:
    products = catalog["products"]
    if not isinstance(products, list) or not products:
        raise ValueError("Справочник должен содержать список товаров.")
    skus = set()
    for product in products:
        sku = product["sku"]
        if not isinstance(sku, str) or not sku.strip() or sku.strip() in skus:
            raise ValueError(f"Пустой или повторяющийся SKU в справочнике: {sku!r}")
        skus.add(sku.strip())
    defaults = catalog["default_thresholds"]
    rows = []
    for stream, marketplace, id_field in (
        (wb_csv, "WB", "wb_id"), (ozon_csv, "Ozon", "ozon_id"),
    ):
        by_id = {}
        for product in products:
            raw_id = product[id_field]
            if not isinstance(raw_id, str):
                raise ValueError(f"Артикул {id_field} должен быть строкой: {raw_id!r}")
            source_id = "".join(raw_id.split())
            if not source_id or source_id in by_id:
                raise ValueError(f"Invalid or duplicate catalog {id_field}: {source_id!r}")
            by_id[source_id] = product
        rows.extend(_read_marketplace(stream, marketplace, by_id))
    if not rows:
        raise ValueError("В исходных выгрузках нет строк.")
    seen = set()
    for row in rows:
        key = tuple(row[field] for field in REPORT_KEY_FIELDS)
        if key in seen:
            raise ValueError(f"Повторяющаяся запись за {key[0]}: {key[1]} {key[2]}")
        seen.add(key)
    return rows, defaults


def load_reports_from_paths(
    wb_path: Path, ozon_path: Path, catalog_path: Path,
) -> tuple[list[dict], dict]:
    with (
        wb_path.open(encoding="utf-8-sig", newline="") as wb,
        ozon_path.open(encoding="utf-8-sig", newline="") as ozon,
        catalog_path.open(encoding="utf-8-sig") as catalog,
    ):
        return load_marketplace_reports(wb, ozon, catalog)
