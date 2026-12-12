"""Дневные показатели продаж и цен для Wildberries и Ozon."""

import argparse
import csv
import math
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean
from typing import Iterable, Mapping

from marketplace_reports import (
    NUMERIC_FIELDS,
    find_reports,
    load_marketplace_reports as load_marketplace_reports,
    load_reports_from_paths,
    read_number,
)


KEY_FIELDS = ("date", "marketplace", "sku")
METRIC_FIELDS = KEY_FIELDS + ("revenue_rub", "profit_per_buyout_rub", "price_index")
ALERT_FIELDS = KEY_FIELDS + (
    "rule", "value", "threshold", "reference_value",
)
@dataclass(frozen=True)
class Thresholds:
    orders_drop_pct: float = 30.0
    order_baseline_days: int = 7
    price_index_low: float = 0.85
    price_index_high: float = 1.15

    @classmethod
    def from_catalog_defaults(cls, defaults: Mapping) -> "Thresholds":
        return cls(
            orders_drop_pct=float(defaults["sales_drop_pct"]),
            price_index_low=float(defaults["price_index_min"]),
            price_index_high=float(defaults["price_index_max"]),
        )

    def __post_init__(self):
        if not 0 < self.orders_drop_pct <= 100:
            raise ValueError("orders_drop_pct must be in (0, 100]")
        if type(self.order_baseline_days) is not int or self.order_baseline_days < 1:
            raise ValueError("order_baseline_days must be a positive integer")
        if not (0 < self.price_index_low < self.price_index_high < math.inf):
            raise ValueError("Price bounds must be finite and satisfy 0 < low < high")


def _group_sales_by_day(rows: Iterable[Mapping]) -> dict:
    groups = {}
    for row_number, row in enumerate(rows, start=1):
        try:
            day = row["date"]
            if isinstance(day, datetime):
                day = day.date()
            elif not isinstance(day, date):
                day = date.fromisoformat(day)
            marketplace, sku = row["marketplace"], row["sku"]
            if not all(isinstance(value, str) and value.strip() for value in (marketplace, sku)):
                raise ValueError("marketplace and sku must be nonempty strings")
            group = groups.setdefault((marketplace, sku), {})
            if day in group:
                raise ValueError(f"duplicate key ({day}, {marketplace}, {sku})")
            group[day] = {field: read_number(row, field) for field in NUMERIC_FIELDS}
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Input row {row_number}: {error}") from error
    return groups


def _daily_metrics(sale: Mapping) -> dict:
    bought = sale["bought_qty"]
    revenue = bought * sale["sale_price"]
    profit = (
        revenue - sale["commission_rub"] - sale["logistics_rub"]
        - bought * sale["cost_price"]
    )
    competitor_price = sale["competitor_price"]
    return {
        "revenue_rub": revenue,
        "profit_per_buyout_rub": profit / bought if bought else None,
        "price_index": sale["sale_price"] / competitor_price if competitor_price else None,
    }


def _price_alert(price_index, thresholds: Thresholds):
    if price_index is None:
        return None
    if price_index < thresholds.price_index_low:
        rule, limit = "price_index_low", thresholds.price_index_low
    elif price_index > thresholds.price_index_high:
        rule, limit = "price_index_high", thresholds.price_index_high
    else:
        return None
    return {
        "rule": rule, "value": price_index, "threshold": limit,
        "reference_value": None,
    }


def _order_drop(day: date, sales_by_day: Mapping, baseline_days: int):
    previous_orders = []
    for offset in range(1, baseline_days + 1):
        previous_sale = sales_by_day.get(day - timedelta(days=offset))
        if previous_sale is None:
            return None
        previous_orders.append(previous_sale["ordered_qty"])

    baseline = mean(previous_orders)
    if baseline <= 0:
        return None
    current_orders = sales_by_day[day]["ordered_qty"]
    drop_pct = (baseline - current_orders) * 100 / baseline
    return baseline, drop_pct


def analyze_sales(
    rows: Iterable[Mapping],
    thresholds: Thresholds = Thresholds(),
    *,
    include_order_baseline: bool = False,
) -> tuple[list[dict], list[dict]]:
    groups = _group_sales_by_day(rows)
    metrics, alerts = [], []
    for (marketplace, sku), sales_by_day in sorted(groups.items()):
        for day, sale in sorted(sales_by_day.items()):
            key = {"date": day.isoformat(), "marketplace": marketplace, "sku": sku}
            daily = _daily_metrics(sale)
            order_drop = _order_drop(day, sales_by_day, thresholds.order_baseline_days)
            if include_order_baseline:
                baseline, drop_pct = order_drop if order_drop is not None else (None, None)
                daily.update(order_baseline=baseline, orders_drop_pct=drop_pct)
            metrics.append({**key, **daily})

            price_alert = _price_alert(daily["price_index"], thresholds)
            if price_alert is not None:
                alerts.append({**key, **price_alert})
            if order_drop is not None:
                baseline, drop_pct = order_drop
                if drop_pct >= thresholds.orders_drop_pct:
                    alerts.append({
                        **key, "rule": "orders_drop", "value": drop_pct,
                        "threshold": thresholds.orders_drop_pct, "reference_value": baseline,
                    })
    return metrics, alerts


def _parse_args():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input_csv", type=Path, nargs="?", help="Готовая общая таблица CSV")
    parser.add_argument("--input-dir", type=Path, help="Папка с тремя исходными файлами. По умолчанию Downloads")
    parser.add_argument("--wb", type=Path, help="Путь к исходной выгрузке WB")
    parser.add_argument("--ozon", type=Path, help="Путь к исходной выгрузке Ozon")
    parser.add_argument("--catalog", type=Path, help="Путь к справочнику JSON")
    parser.add_argument("--delimiter", default=",", help="Разделитель готовой общей таблицы")
    parser.add_argument("--output-dir", type=Path, default=Path("analyst1_results"), help="Папка для двух отчётов")
    parser.add_argument("--orders-drop-pct", type=float, help="Порог падения заказов в процентах")
    parser.add_argument("--order-baseline-days", type=int, help="Длина окна сравнения в днях")
    parser.add_argument("--price-index-low", type=float, help="Нижний порог индекса цен")
    parser.add_argument("--price-index-high", type=float, help="Верхний порог индекса цен")
    args = parser.parse_args()

    explicit_paths = (args.wb, args.ozon, args.catalog)
    if any(explicit_paths) and not all(explicit_paths):
        parser.error("Укажи все три параметра: --wb, --ozon и --catalog")
    if sum((bool(args.input_csv), bool(args.input_dir), all(explicit_paths))) > 1:
        parser.error("Выбери один способ загрузки: общая таблица, папка или три пути к файлам")
    return parser, args


def _read_normalized_csv(path: Path, delimiter: str) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, delimiter=delimiter)
        missing = set(KEY_FIELDS + NUMERIC_FIELDS).difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"В общей таблице нет столбцов {', '.join(sorted(missing))}")
        return list(reader)


def _load_input(args):
    if args.input_csv is not None:
        rows = _read_normalized_csv(args.input_csv, args.delimiter)
        return rows, Thresholds(), (args.input_csv,)

    source_paths = (args.wb, args.ozon, args.catalog)
    if args.wb is None:
        source_paths = find_reports(args.input_dir or Path.home() / "Downloads")

    rows, catalog_defaults = load_reports_from_paths(*source_paths)
    return rows, Thresholds.from_catalog_defaults(catalog_defaults), source_paths


def _write_reports(folder: Path, metrics, alerts, source_paths):
    reports = (
        (folder / "analyst1_metrics.csv", METRIC_FIELDS, metrics),
        (folder / "analyst1_alerts.csv", ALERT_FIELDS, alerts),
    )
    sources = {path.resolve() for path in source_paths}
    if any(path.resolve() in sources for path, _, _ in reports):
        raise ValueError("Путь к отчёту совпадает с одним из исходных файлов")
    folder.mkdir(parents=True, exist_ok=True)
    for path, fields, records in reports:
        with path.open("w", encoding="utf-8-sig", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=fields)
            writer.writeheader()
            writer.writerows(records)


def main():
    parser, args = _parse_args()
    try:
        rows, defaults, source_paths = _load_input(args)
        overrides = {
            field: value
            for field, value in vars(args).items()
            if field in vars(defaults) and value is not None
        }
        metrics, alerts = analyze_sales(rows, replace(defaults, **overrides))
        _write_reports(args.output_dir, metrics, alerts, source_paths)
    except (OSError, KeyError, ValueError, TypeError, csv.Error) as error:
        parser.exit(2, f"Ошибка: {error}\n")
    print(
        f"Строк с метриками: {len(metrics)}. Срабатываний: {len(alerts)}. "
        f"Отчёты: {args.output_dir.resolve()}"
    )


if __name__ == "__main__":
    main()
