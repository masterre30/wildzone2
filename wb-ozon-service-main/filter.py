"""Подготовка общей таблицы WB и Ozon для дашборда и выгрузки CSV."""

import argparse
import csv
import json
from io import StringIO
from pathlib import Path

from marketplace_reports import find_reports, normalize_reports


ROOT = Path(__file__).resolve().parent
CSV_COLUMNS = {
    "date": "date",
    "platform": "platform",
    "sku": "sku",
    "article": "article",
    "product_name": "product_name",
    "seller_price": "sale_price",
    "benchmark_price": "competitor_price",
    "orders": "ordered_qty",
    "delivered": "bought_qty",
    "returned": "returned_qty",
    "stock": "stock_qty",
    "commission_rub": "commission_rub",
    "logistics_rub": "logistics_rub",
    "cost_price": "cost_price",
}


def read_sources(folder=ROOT / "task"):
    return tuple(path.read_bytes() for path in find_reports(folder))


def normalize_sources(wb_csv, ozon_csv, catalog_json):
    with (
        StringIO(wb_csv.decode("utf-8-sig"), newline="") as wb,
        StringIO(ozon_csv.decode("utf-8-sig"), newline="") as ozon,
        StringIO(catalog_json.decode("utf-8-sig")) as catalog_file,
    ):
        catalog = json.load(catalog_file)
        rows, thresholds = normalize_reports(wb, ozon, catalog)

    products = {product["sku"].strip(): product for product in catalog["products"]}
    for row in rows:
        product = products[row["sku"]]
        is_wb = row["marketplace"] == "WB"
        row["platform"] = "Wildberries" if is_wb else "Ozon"
        row["article"] = "".join(product["wb_id" if is_wb else "ozon_id"].split())
        row["product_name"] = product.get("title", row["sku"])
    return rows, catalog, thresholds


def marketplace_csv(rows):
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(CSV_COLUMNS))
    writer.writeheader()
    for row in rows:
        record = {column: row[field] for column, field in CSV_COLUMNS.items()}
        for column in ("sku", "article", "product_name"):
            value = record[column]
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                record[column] = "'" + value
        writer.writerow(record)
    return output.getvalue().encode("utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "task")
    parser.add_argument("--output", type=Path, default=Path("marketplace_result.csv"))
    args = parser.parse_args()
    try:
        inputs = find_reports(args.data_dir)
        if args.output.resolve() in {path.resolve() for path in inputs}:
            raise ValueError("Укажите для отчёта отдельный файл.")
        rows, _, _ = normalize_sources(*(path.read_bytes() for path in inputs))
        args.output.write_bytes(marketplace_csv(rows))
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        parser.exit(2, f"Ошибка: {error}\n")
    print(f"Строк: {len(rows)}. Файл: {args.output}")


if __name__ == "__main__":
    main()
