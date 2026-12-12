"""Локальный дашборд продаж и остатков WB и Ozon."""

import csv
from datetime import date
from html import escape
from io import BytesIO
from math import isfinite
from pathlib import Path

import pandas as pd
import streamlit as st

from analyst1 import KEY_FIELDS, Thresholds, analyze_sales
from analyst_2 import calculate_metrics
from filter import marketplace_csv, normalize_sources, read_sources


KEYS = list(KEY_FIELDS)
DEMO_CASES = {
    "WB SKU-105 · Цена и падение заказов": ("WB", "SKU-105", date(2026, 12, 5)),
    "Ozon SKU-102 · Завышенная цена": ("Ozon", "SKU-102", date(2026, 12, 4)),
    "WB SKU-106 · Всплеск возвратов": ("WB", "SKU-106", date(2026, 11, 30)),
    "WB SKU-104 · Нулевой остаток": ("WB", "SKU-104", date(2026, 12, 4)),
}
PLATFORMS = {"WB": "Wildberries", "Ozon": "Ozon"}
PLATFORM_COLORS = {"WB": ("#7C14CD", "#A147CF"), "Ozon": ("#0259FA", "#3B80E6")}
PLATFORM_BACKGROUNDS = {"WB": "#F3E8FC", "Ozon": "#E8F1FF"}
ASSETS = Path(__file__).with_name("assets")
PAGES = ("Обзор", "Аномалии", "Отчёты")
MONTHS = "янв фев мар апр май июн июл авг сен окт ноя дек".split()
THRESHOLD_CONTROLS = {
    "sales_drop_pct": ("Падение заказов, %", 0.1, 100.0, 1.0),
    "max_return_rate_pct": ("Максимальная доля возвратов, %", 0.0, 100.0, 1.0),
    "price_index_min": ("Индекс цен от", 0.01, None, 0.01),
    "price_index_max": ("Индекс цен до", 0.01, None, 0.01),
    "min_stock_days": ("Минимальный запас, дней", 0.0, None, 1.0),
}
RULES = {
    "price_index_low": "Индекс цен ниже коридора",
    "price_index_high": "Индекс цен выше коридора",
    "orders_drop": "Падение заказов",
    "high_return_rate": "Высокая доля возвратов",
    "low_stock": "Низкий запас",
    "out_of_stock": "Нулевой остаток",
}
LABELS = {
    "date": "Дата", "marketplace": "Площадка", "sku": "SKU", "article": "Артикул",
    "product_name": "Товар", "orders": "Заказы, шт.", "buyouts": "Выкупы, шт.",
    "returns": "Возвраты, шт.", "stock": "Остаток, шт.",
    "revenue_rub": "Выручка, ₽", "profit_per_buyout_rub": "Прибыль на выкуп, ₽",
    "price_index": "Индекс цен", "buyout_rate_pct": "Выкуп, %",
    "return_rate_pct": "Возвраты, %", "stock_days": "Запас, дней",
    "avg_daily_buyouts_7d": "Выкупы за 7 дней, шт./день",
    "rule": "Аномалия", "value": "Значение", "threshold": "Порог",
    "reference_value": "База сравнения", "severity": "Критичность",
}

WILDZONE_LOGO_SVG = """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 112" width="168" height="52" role="img" aria-label="WildZon(e) ДИКАЯ ЗОНА">
  <g font-family="'Nunito', 'Rubik', 'Segoe UI', Roboto, Arial, sans-serif" font-weight="800" letter-spacing="-1.2">
    <text x="4" y="64" font-size="60" fill="#7C14CD">Wild</text>
    <text x="148" y="64" font-size="60" fill="#0259FA">Zon(e)</text>
  </g>
  <g font-family="'Rubik', 'Montserrat', 'Arial Black', sans-serif" font-weight="900" font-style="italic" letter-spacing="0.6">
    <text x="122" y="98" font-size="25" fill="#7C14CD">ДИКАЯ</text>
    <text x="228" y="98" font-size="25" fill="#0259FA">ЗОНА</text>
  </g>
</svg>
""".strip()


def layout_and_theme_css(dark_mode: bool) -> str:
    """Воздушная плоская вёрстка с чёткими линиями-разделителями, острыми линиями графиков и поддержкой тем."""
    if dark_mode:
        palette = """
        :root {
            color-scheme: dark;
            --wz-bg: #0E1117;
            --wz-surface: #141922;
            --wz-control: #1B212D;
            --wz-line: #28303E;
            --wz-line-strong: #374151;
            --wz-text: #E6EDF3;
            --wz-muted: #8B949E;
            --wz-wb-soft: rgba(161, 71, 207, 0.14);
            --wz-ozon-soft: rgba(59, 128, 230, 0.14);
        }
        """
        dataframe_vars = """
        [data-testid="stDataFrame"] [data-testid="glideDataEditor"] {
            --gdg-bg-cell: #0E1117;
            --gdg-bg-cell-medium: #141922;
            --gdg-bg-header: #141922;
            --gdg-bg-header-has-focus: #1B212D;
            --gdg-bg-header-hovered: #1B212D;
            --gdg-text-dark: #E6EDF3;
            --gdg-text-medium: #9BA3AF;
            --gdg-text-light: #8B949E;
            --gdg-text-header: #E6EDF3;
            --gdg-border-color: #28303E;
            --gdg-horizontal-border-color: #28303E;
        }
        """
    else:
        palette = """
        :root {
            color-scheme: light;
            --wz-bg: #FFFFFF;
            --wz-surface: #F8FAFC;
            --wz-control: #F8FAFC;
            --wz-line: #E5E7EB;
            --wz-line-strong: #D1D5DB;
            --wz-text: #111827;
            --wz-muted: #6B7280;
            --wz-wb-soft: #F3E8FC;
            --wz-ozon-soft: #E8F1FF;
        }
        """
        dataframe_vars = """
        [data-testid="stDataFrame"] [data-testid="glideDataEditor"] {
            --gdg-bg-cell: #FFFFFF;
            --gdg-bg-cell-medium: #F9FAFB;
            --gdg-bg-header: #F8FAFC;
            --gdg-bg-header-has-focus: #F1F5F9;
            --gdg-bg-header-hovered: #F1F5F9;
            --gdg-text-dark: #111827;
            --gdg-text-medium: #4B5563;
            --gdg-text-light: #6B7280;
            --gdg-text-header: #111827;
            --gdg-border-color: #E5E7EB;
            --gdg-horizontal-border-color: #E5E7EB;
        }
        """

    return f"""
    <style>
    {palette}

    .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stHeader"] {{
        background-color: var(--wz-bg) !important;
        color: var(--wz-text) !important;
    }}
    h1, h2, h3, h4, p, span, label, div {{
        color: var(--wz-text);
    }}
    [data-testid="stCaptionContainer"] p, small {{
        color: var(--wz-muted) !important;
    }}

    /* Логотип остаётся ярким в обеих темах */
    .wz-logo svg {{
        display: block;
        width: 154px;
        height: auto;
        max-height: 52px;
        filter: none !important;
    }}

    /* Верхняя шапка — ровная нижняя линия */
    .st-key-masthead {{
        background: transparent !important;
        border: none !important;
        border-bottom: 1px solid var(--wz-line) !important;
        border-radius: 0 !important;
        box-shadow: none !important;
        padding: 0 0 0.75rem 0 !important;
        margin-bottom: 1rem !important;
    }}

    /* Панель фильтров без лишней коробки, с выровненными по высоте элементами */
    .st-key-filter_bar {{
        background: transparent !important;
        border: none !important;
        border-bottom: 1px solid var(--wz-line) !important;
        border-radius: 0 !important;
        box-shadow: none !important;
        padding: 0 0 0.9rem 0 !important;
        margin-bottom: 1rem !important;
    }}
    .st-key-filter_bar [data-baseweb="input"] > div,
    .st-key-filter_bar button,
    .st-key-date_control button,
    .st-key-masthead button {{
        min-height: 38px !important;
        height: 38px !important;
        border-radius: 8px !important;
        background-color: var(--wz-control) !important;
        border: 1px solid var(--wz-line-strong) !important;
        color: var(--wz-text) !important;
        box-shadow: none !important;
    }}
    input, textarea {{
        color: var(--wz-text) !important;
    }}
    input::placeholder {{
        color: var(--wz-muted) !important;
    }}

    /* Радио-переключатели вкладок и площадок */
    div[role="radiogroup"] {{
        background: transparent !important;
        border: none !important;
        gap: 0.75rem;
    }}
    .st-key-masthead div[role="radiogroup"] label {{
        padding: 0.35rem 0.25rem !important;
        border-bottom: 2px solid transparent !important;
        border-radius: 0 !important;
        background: transparent !important;
    }}
    .st-key-masthead div[role="radiogroup"] label[data-checked="true"],
    .st-key-masthead div[role="radiogroup"] label:has(input:checked) {{
        border-bottom: 2px solid #7C14CD !important;
        font-weight: 600;
    }}

    /* KPI-метрики: плоские, разделены тонкими вертикальными линиями */
    [class*="st-key-kpis_"] {{
        border-bottom: 1px solid var(--wz-line);
        padding-bottom: 1rem;
        margin-bottom: 1.1rem;
    }}
    [class*="st-key-kpis_"] [data-testid="column"]:not(:last-child) {{
        border-right: 1px solid var(--wz-line);
        padding-right: 1rem;
    }}
    [class*="st-key-kpis_"] [data-testid="stMetric"] {{
        background: transparent !important;
        border: none !important;
        box-shadow: none !important;
        padding: 0.15rem 0 !important;
    }}
    [data-testid="stMetricLabel"] p {{
        color: var(--wz-muted) !important;
    }}

    /* График и блок внимания — разделены аккуратной вертикальной линией */
    .st-key-overview_charts {{
        border-bottom: 1px solid var(--wz-line);
        padding-bottom: 1.1rem;
        margin-bottom: 1.1rem;
    }}
    .st-key-trend_panel,
    .st-key-attention_panel,
    .st-key-sku_summary {{
        background: transparent !important;
        border: none !important;
        border-radius: 0 !important;
        box-shadow: none !important;
        padding: 0 !important;
    }}
    .st-key-attention_panel {{
        border-left: 1px solid var(--wz-line) !important;
        padding-left: 1.25rem !important;
    }}

    /* Заставляем линии Vega-Lite / st.line_chart отрисовываться строго острыми углами */
    .stVegaLiteChart svg path {{
        stroke-linejoin: miter !important;
        stroke-linecap: butt !important;
    }}

    /* Карточки в блоке «Требуют внимания» */
    .attention-item {{
        display: grid;
        grid-template-columns: 1fr auto;
        gap: 0.2rem 0.5rem;
        padding: 0.65rem 0.8rem;
        border-radius: 8px;
        border: 1px solid var(--wz-line);
        margin-bottom: 0.55rem;
        background-color: var(--wz-surface);
    }}
    .attention-item--wb {{
        background-color: var(--wz-wb-soft);
        border-left: 3px solid #7C14CD;
    }}
    .attention-item--ozon {{
        background-color: var(--wz-ozon-soft);
        border-left: 3px solid #0259FA;
    }}
    .attention-item time,
    .attention-item span {{
        color: var(--wz-muted) !important;
        font-size: 0.83rem;
    }}
    .attention-item span {{
        grid-column: 1 / -1;
    }}

    /* Селекты и поповеры */
    [data-baseweb="select"] > div,
    [data-baseweb="popover"] > div {{
        background-color: var(--wz-surface) !important;
        border-color: var(--wz-line-strong) !important;
        color: var(--wz-text) !important;
    }}

    /* Таблицы */
    [data-testid="stDataFrame"] {{
        border: 1px solid var(--wz-line) !important;
        border-radius: 8px !important;
    }}
    {dataframe_vars}
    </style>
    """


@st.cache_data(show_spinner=False, max_entries=8)
def load_dataset(sources):
    rows, catalog, defaults = normalize_sources(*sources)
    thresholds = {}
    for field, (label, low, high, _) in THRESHOLD_CONTROLS.items():
        value = float(defaults[field])
        if not isfinite(value) or value < low or (high is not None and value > high):
            raise ValueError(f"Недопустимый порог в справочнике: {label}.")
        thresholds[field] = value
    Thresholds.from_catalog_defaults(thresholds)
    return rows, catalog, thresholds


def inventory_alerts(metrics, thresholds):
    alerts = []
    for row in metrics:
        key = {field: row[field] for field in KEYS}
        if not row["alerts"]:
            continue
        for rule in row["alerts"].split("|"):
            if rule == "high_return_rate":
                value, limit = row["return_rate_pct"], thresholds["max_return_rate_pct"]
            elif rule == "low_stock":
                value, limit = row["stock_days"], thresholds["min_stock_days"]
            else:
                value = limit = 0
            alerts.append({**key, "rule": rule, "value": value, "threshold": limit,
                           "reference_value": None})

    return alerts


@st.cache_data(show_spinner=False, max_entries=16)
def calculate_dashboard(rows, thresholds):
    sales, alerts = analyze_sales(rows, Thresholds.from_catalog_defaults(thresholds))
    inventory = calculate_metrics(rows, thresholds)
    alerts.extend(inventory_alerts(inventory, thresholds))

    products = pd.DataFrame(rows)[KEYS + ["article", "product_name"]]
    daily = (
        pd.DataFrame(sales)
        .merge(pd.DataFrame(inventory).drop(columns="alerts"), on=KEYS, validate="one_to_one")
        .merge(products, on=KEYS, validate="one_to_one")
        .sort_values(KEYS)
    )
    for field in ("profit_per_buyout_rub", "stock_days", "price_index", "avg_daily_buyouts_7d"):
        daily[field] = pd.to_numeric(daily[field])
    anomalies = pd.DataFrame(
        alerts, columns=KEYS + ["rule", "value", "threshold", "reference_value"],
    ).sort_values("date", ascending=False, kind="stable")
    rule, value = anomalies["rule"], anomalies["value"]
    critical = (
        rule.eq("out_of_stock")
        | (rule.eq("price_index_high") & value.ge(thresholds["price_index_max"] + 0.1))
        | (rule.eq("orders_drop") & value.ge(60))
        | (rule.eq("high_return_rate") & value.ge(25))
        | (rule.eq("low_stock") & value.le(2))
    )
    anomalies["severity"] = critical.map({True: "Критическая", False: "Предупреждение"})
    return daily, anomalies


def select_rows(frame, interval, marketplace, products):
    start, end = interval
    selected = frame["date"].between(start.isoformat(), end.isoformat())
    if marketplace != "all":
        selected &= frame["marketplace"].eq(marketplace)
    if products is not None:
        selected &= pd.MultiIndex.from_frame(frame[["marketplace", "sku"]]).isin(products)
    return frame.loc[selected].copy()


def ratio(numerator, denominator, scale=1):
    return numerator / denominator * scale if denominator else None


def summarize(daily, per_marketplace):
    snapshot = daily.groupby(["marketplace", "sku"], sort=False).tail(1)
    groups = ["sku", "marketplace"] if per_marketplace else ["sku"]
    quantities = daily.assign(profit=daily["profit_per_buyout_rub"].fillna(0) * daily["buyouts"])
    totals = quantities.groupby(groups, as_index=False).agg(
        product_name=("product_name", "first"),
        orders=("orders", "sum"), buyouts=("buyouts", "sum"), returns=("returns", "sum"),
        revenue_rub=("revenue_rub", "sum"), profit=("profit", "sum"),
        price_index=("price_index", "mean"),
    )
    if per_marketplace:
        stock = snapshot[groups + ["stock", "stock_days"]]
    else:
        stock = snapshot.groupby(groups, as_index=False).agg(
            stock=("stock", "sum"),
            daily_buyouts=("avg_daily_buyouts_7d", lambda values: values.sum(min_count=len(values))),
        )
        stock["stock_days"] = stock["stock"] / stock["daily_buyouts"].replace(0, float("nan"))
        stock.loc[stock["stock"].eq(0), "stock_days"] = 0.0
        stock = stock.drop(columns="daily_buyouts")
    totals["profit_per_buyout_rub"] = totals["profit"] / totals["buyouts"].replace(0, float("nan"))
    totals["buyout_rate_pct"] = totals["buyouts"] / totals["orders"].replace(0, float("nan")) * 100
    totals["return_rate_pct"] = totals["returns"] / totals["orders"].replace(0, float("nan")) * 100
    summary = totals.drop(columns="profit").merge(stock, on=groups)
    if not per_marketplace:
        platforms = snapshot.groupby("sku")["marketplace"].agg(
            lambda codes: " + ".join(PLATFORMS[code] for code in PLATFORMS if code in set(codes)),
        )
        summary.insert(1, "marketplace", summary["sku"].map(platforms))
    return summary.sort_values("revenue_rub", ascending=False)


def display_frame(frame):
    return frame.replace({"marketplace": PLATFORMS, "rule": RULES}).rename(columns=LABELS)


def show_table(frame, preferred_columns=()):
    dark_mode = st.session_state.get("dark_mode", False)
    dark_bg = {"WB": "rgba(161, 71, 207, 0.22)", "Ozon": "rgba(59, 128, 230, 0.22)"}
    dark_fg = {"WB": "#D8B4FE", "Ozon": "#93C5FD"}
    styles = {
        label: (
            f"color: {dark_fg[code]}; background-color: {dark_bg[code]}"
            if dark_mode
            else f"color: {PLATFORM_COLORS[code][0]}; background-color: {PLATFORM_BACKGROUNDS[code]}"
        )
        for code, label in PLATFORMS.items()
    }
    styled = frame.round(2).style.map(lambda label: styles.get(label, ""), subset=["Площадка"])
    column_order = list(dict.fromkeys([*preferred_columns, *frame.columns]))
    marketplace_column = st.column_config.TextColumn("Площадка", width="small")
    st.dataframe(styled, hide_index=True, column_order=column_order,
                 column_config={"Площадка": marketplace_column}, use_container_width=True)


def navigate(page):
    st.session_state["view"] = page


def render_header():
    with st.container(key="masthead"):
        logo, navigation, theme_slot, export_slot = st.columns(
            [1.15, 3.05, 0.7, 0.9], vertical_alignment="center"
        )
        logo_path = ASSETS / "wildzone-logo.svg"
        logo_svg = logo_path.read_text(encoding="utf-8") if logo_path.exists() else WILDZONE_LOGO_SVG
        logo.html(f'<div class="wz-logo">{logo_svg}</div>')
        page = navigation.radio("Раздел", PAGES, horizontal=True, key="view", label_visibility="collapsed")
        dark_mode = st.session_state.get("dark_mode", False)
        if theme_slot.button(
            "Светлая" if dark_mode else "Тёмная",
            icon=":material/light_mode:" if dark_mode else ":material/dark_mode:",
            key="theme_toggle",
            use_container_width=True,
        ):
            st.session_state["dark_mode"] = not dark_mode
            st.rerun()
    return page, export_slot


@st.cache_data(show_spinner=False, max_entries=16)
def excel_report(summary, daily, anomalies):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for name, table in (
            ("Сводка", summary), ("Данные по дням", daily), ("Аномалии", anomalies),
        ):
            if "Дата" in table:
                table = table.assign(Дата=pd.to_datetime(table["Дата"]).dt.date)
            table.to_excel(writer, sheet_name=name, index=False)
            sheet = writer.sheets[name]
            sheet.freeze_panes = "C2"
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                width = max(len(str(cell.value or "")) for cell in column)
                sheet.column_dimensions[column[0].column_letter].width = min(max(width + 2, 12), 44)
                for cell in column:
                    if cell.data_type == "f":
                        cell.data_type = "s"
                    elif isinstance(cell.value, float):
                        cell.number_format = "0.00"
    return output.getvalue()


def format_metric(value, digits, unit=""):
    if pd.isna(value):
        return "—"
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",") + unit


def render_kpis(daily):
    orders, buyouts = daily["orders"].sum(), daily["buyouts"].sum()
    profit = (daily["profit_per_buyout_rub"] * daily["buyouts"]).sum()
    stats = (
        ("Выручка", format_metric(daily["revenue_rub"].sum(), 0, " ₽")),
        ("Прибыль на выкуп", format_metric(ratio(profit, buyouts), 0, " ₽")),
        ("Доля выкупа", format_metric(ratio(buyouts, orders, 100), 1, "%")),
        ("Возвраты", format_metric(ratio(daily["returns"].sum(), orders, 100), 1, "%")),
    )
    platforms = daily["marketplace"].unique()
    slot = platforms[0].lower() if len(platforms) == 1 else "all"
    with st.container(key=f"kpis_{slot}"):
        for column, (label, value) in zip(st.columns(4), stats):
            column.metric(label, value)


def render_chart(daily, thresholds):
    charts = {
        "Выручка по площадкам": ("revenue_rub",),
        "Заказы и выкупы": ("orders", "buyouts"),
        "Выкуп и возвраты": ("buyout_rate_pct", "return_rate_pct"),
        "Остатки": ("stock",),
        "Индекс цен": ("price_index",),
    }
    title, control = st.columns([1.65, 1], gap="small", vertical_alignment="center")
    chart = control.selectbox("Показатель графика", list(charts), label_visibility="collapsed",
                              format_func=lambda name: "Выручка" if name == "Выручка по площадкам" else name)
    title.subheader(chart)
    fields = charts[chart]
    daily_totals = daily.groupby(["date", "marketplace"]).agg(
        revenue_rub=("revenue_rub", "sum"),
        orders=("orders", "sum"), buyouts=("buyouts", "sum"), returns=("returns", "sum"),
        stock=("stock", "sum"), price_index=("price_index", "mean"),
    )
    order_count = daily_totals["orders"].replace(0, float("nan"))
    daily_totals["buyout_rate_pct"] = daily_totals["buyouts"] / order_count * 100
    daily_totals["return_rate_pct"] = daily_totals["returns"] / order_count * 100

    series = {}
    colors = []
    present = daily_totals.index.get_level_values("marketplace")
    for marketplace, label in PLATFORMS.items():
        if marketplace not in present:
            continue
        marketplace_days = daily_totals.xs(marketplace, level="marketplace")
        for field, color in zip(fields, PLATFORM_COLORS[marketplace]):
            name = label if len(fields) == 1 else f"{label} · {LABELS[field]}"
            series[name] = marketplace_days[field]
            colors.append(color)

    chart_data = pd.DataFrame(series)
    dark_mode = st.session_state.get("dark_mode", False)
    threshold_colors = ["#6E7681", "#9BA3AF"] if dark_mode else ["#98A2B3", "#475467"]
    if chart == "Индекс цен":
        chart_data["Нижний порог"] = thresholds["price_index_min"]
        chart_data["Верхний порог"] = thresholds["price_index_max"]
        colors.extend(threshold_colors)
    if chart == "Выкуп и возвраты":
        chart_data["Порог возвратов, %"] = thresholds["max_return_rate_pct"]
        colors.append(threshold_colors[1])
    chart_data.index = pd.to_datetime(chart_data.index).rename("Дата")
    y_labels = {
        "Выручка по площадкам": "₽",
        "Заказы и выкупы": "Единиц",
        "Выкуп и возвраты": "%",
        "Остатки": "Единиц",
        "Индекс цен": "Индекс",
    }
    st.line_chart(chart_data, y=list(chart_data), x_label="Дата", y_label=y_labels[chart],
                  color=colors, height=300)


def set_filters(interval, marketplace="all", sku=None):
    st.session_state.update(period_start=interval[0], period_end=interval[1], marketplace=marketplace, search="")
    for code in PLATFORMS:
        st.session_state[f"skus_{code.lower()}"] = [sku] if code == marketplace and sku else []


def reset_filters(date_bounds):
    st.session_state.pop("demo", None)
    set_filters(date_bounds)


def select_demo(date_bounds):
    chosen = DEMO_CASES.get(st.session_state.demo)
    if chosen:
        marketplace, sku, since = chosen
        set_filters((max(since, date_bounds[0]), date_bounds[1]), marketplace, sku)


def reset_thresholds(defaults):
    for field in THRESHOLD_CONTROLS:
        st.session_state[field] = float(defaults[field])


def period_label(start, end):
    if start is None or end is None:
        return "Выбрать период"
    first = f"{start.day} {MONTHS[start.month - 1]}"
    if start.year != end.year:
        first += f" {start.year}"
    return f"{first} — {end.day} {MONTHS[end.month - 1]} {end.year}"


def date_filter(rows, slot):
    dates = [date.fromisoformat(row["date"]) for row in rows]
    bounds = min(dates), max(dates)
    start = st.session_state.setdefault("period_start", bounds[0])
    end = st.session_state.setdefault("period_end", bounds[1])
    with slot.popover(period_label(start, end), icon=":material/calendar_today:", use_container_width=True):
        options = dict(value=None, min_value=bounds[0], max_value=bounds[1], format="DD.MM.YYYY")
        start = st.date_input("Дата с", key="period_start", **options)
        end = st.date_input("Дата по", key="period_end", **options)
    return (start, end), bounds


def advanced_filters(rows, defaults, panel, marketplace, bounds):
    products = {code: {} for code in PLATFORMS}
    last_dates = {}
    for row in rows:
        code, sku = row["marketplace"], row["sku"]
        products[code][sku] = f"{row['product_name']} · {row['article']}"
        day = date.fromisoformat(row["date"])
        last_dates[code, sku] = max(last_dates.get((code, sku), day), day)

    with panel:
        demos = [name for name, (market, sku, since) in DEMO_CASES.items()
                 if last_dates.get((market, sku), date.min) >= since]
        if demos:
            st.selectbox("Контрольный кейс", [None, *demos], key="demo",
                         format_func=lambda value: value or "Выберите кейс",
                         on_change=select_demo, args=(bounds,))
        st.button("Сбросить фильтры", on_click=reset_filters, args=(bounds,), use_container_width=True)
        selection = []
        for code, titles in products.items():
            if marketplace not in ("all", code) or not titles:
                continue
            with st.container(key=f"products_{code.lower()}"):
                chosen = st.multiselect(
                    f"Товары {PLATFORMS[code]}", sorted(titles), key=f"skus_{code.lower()}",
                    format_func=lambda sku, titles=titles: f"{sku} · {titles[sku]}",
                    placeholder="Все товары",
                )
            selection.extend((code, sku) for sku in chosen)
        with st.expander("Пороги аномалий"):
            st.button("Вернуть пороги из справочника", on_click=reset_thresholds, args=(defaults,), use_container_width=True)
            for field in THRESHOLD_CONTROLS:
                st.session_state.setdefault(field, float(defaults[field]))
            thresholds = {
                field: st.number_input(label, min_value=low, max_value=high, step=step,
                                       value=None, key=field)
                for field, (label, low, high, step) in THRESHOLD_CONTROLS.items()
            }
    return selection, thresholds


def matching_products(rows, query, selected):
    selection = set(selected) if selected else None
    words = query.casefold().split()
    if not words:
        return selection
    matches = set()
    for row in rows:
        description = " ".join((row["sku"], row["article"], row["product_name"])).casefold()
        if all(word in description for word in words):
            matches.add((row["marketplace"], row["sku"]))
    return matches if selection is None else matches & selection


def load_inputs(panel):
    sources = st.session_state.get("sources")
    source_error = None
    if sources is None:
        try:
            sources = read_sources()
        except (OSError, ValueError) as error:
            source_error = error
            sources = (None, None, None)
    with panel.expander("Исходные файлы"):
        with st.form("upload"):
            uploads = (
                st.file_uploader("Wildberries", type="csv"),
                st.file_uploader("Ozon", type="csv"),
                st.file_uploader("Справочник SKU и пороги", type="json"),
            )
            applied = st.form_submit_button("Применить выгрузки", use_container_width=True)
        if applied and any(uploads):
            candidate = tuple(upload.getvalue() if upload else current
                              for upload, current in zip(uploads, sources))
            if any(item is None for item in candidate):
                st.error("Загрузите обе выгрузки и справочник.")
            else:
                try:
                    load_dataset(candidate)
                except (ValueError, KeyError, TypeError, csv.Error) as error:
                    st.error(f"Ошибка загрузки: {error}")
                else:
                    st.session_state.sources = sources = candidate
                    source_error = None
                    for key in ("period_start", "period_end", "marketplace", "skus_wb", "skus_ozon", "demo", "search",
                                *THRESHOLD_CONTROLS):
                        st.session_state.pop(key, None)
                    st.success("Выгрузки обновлены.")
        elif applied:
            st.info("Выберите хотя бы один файл.")
    if source_error:
        raise source_error
    dataset = load_dataset(sources)
    st.session_state.sources = sources
    return dataset


def render_attention(alerts):
    st.subheader("Требуют внимания")
    priority = {"out_of_stock": 0, "high_return_rate": 1, "orders_drop": 2,
                "price_index_high": 3, "price_index_low": 4, "low_stock": 5}
    important = alerts[alerts["severity"].eq("Критическая")]
    if important.empty:
        st.caption("Критических аномалий за этот период нет.")
    else:
        latest = important.drop_duplicates(["marketplace", "sku", "rule"])
        ordered = latest.assign(priority=latest["rule"].map(priority)).sort_values(
            ["priority", "date"], ascending=[True, False], kind="stable",
        )
        for row in ordered.drop_duplicates(["marketplace", "sku"]).head(2).itertuples():
            marketplace = escape(row.marketplace)
            sku = escape(row.sku)
            label = escape(RULES[row.rule])
            day = escape(date.fromisoformat(row.date).strftime("%d.%m"))
            st.html(
                f'<div class="attention-item attention-item--{marketplace.lower()}">'
                f'<strong>{marketplace} · {sku}</strong><time>{day}</time>'
                f'<span>{label}</span></div>'
            )
    st.button("Все аномалии", type="tertiary", icon=":material/arrow_forward:",
              on_click=navigate, args=("Аномалии",))


def save_view_setting(name, widget):
    st.session_state[name] = st.session_state[widget]


def filter_alerts(alerts):
    selected = st.session_state.get("alert_types", [])
    severity = st.session_state.get("alert_severity", "Все")
    if selected:
        alerts = alerts[alerts[LABELS["rule"]].isin(selected)]
    if severity != "Все":
        alerts = alerts[alerts[LABELS["severity"]].eq(severity)]
    return alerts


def show_export(target, summary, daily, alerts, label, key):
    target.download_button(
        label, data=excel_report(summary, daily, alerts), key=key,
        file_name="WildZon(e)_report.xlsx", on_click="ignore", use_container_width=True,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def render_dashboard(page, export_slot, rows, daily, alerts, thresholds):
    daily_display, alerts_display = display_frame(daily), display_frame(alerts)

    if page == "Обзор":
        render_kpis(daily)
        with st.container(key="overview_charts"):
            trend, attention = st.columns([2.75, 1], gap="medium")
            with trend.container(key="trend_panel"):
                render_chart(daily, thresholds)
            with attention.container(key="attention_panel"):
                render_attention(alerts)

        with st.container(key="sku_summary"):
            title, grouping = st.columns([2, 1], vertical_alignment="center")
            title.subheader("Сводка по товарам")
            grouping.toggle(
                "Разбить по площадкам", value=st.session_state.get("by_platform", True),
                key="by_platform_widget", on_change=save_view_setting,
                args=("by_platform", "by_platform_widget"),
            )
            summary = display_frame(summarize(daily, st.session_state.get("by_platform", True)))
            show_table(summary, ("SKU", "Площадка", "Товар", "Выручка, ₽",
                                 "Прибыль на выкуп, ₽", "Запас, дней"))
    else:
        summary = display_frame(summarize(daily, st.session_state.get("by_platform", True)))

    if page == "Аномалии":
        st.subheader(f"Аномалии · {len(alerts)}")
        types, priorities = st.columns([2, 1], gap="medium")
        types.multiselect(
            "Типы аномалий", list(RULES.values()), default=st.session_state.get("alert_types", []),
            placeholder="Все аномалии", key="alert_types_widget", on_change=save_view_setting,
            args=("alert_types", "alert_types_widget"),
        )
        severity_options = ["Все", "Критическая", "Предупреждение"]
        priorities.selectbox(
            "Критичность", severity_options, key="alert_severity_widget",
            index=severity_options.index(st.session_state.get("alert_severity", "Все")),
            on_change=save_view_setting, args=("alert_severity", "alert_severity_widget"),
        )
        visible_alerts = filter_alerts(alerts_display)
        if visible_alerts.empty:
            st.info("По выбранным условиям аномалий нет.")
        else:
            show_table(visible_alerts)
    else:
        visible_alerts = filter_alerts(alerts_display)

    show_export(export_slot, summary, daily_display, visible_alerts, "Экспорт", "masthead_export")
    if page == "Отчёты":
        st.subheader("Данные по дням")
        excel_col, csv_col = st.columns(2, vertical_alignment="center")
        show_export(excel_col, summary, daily_display, visible_alerts, "Скачать Excel", "report_export")
        keys = set(daily[KEYS].itertuples(index=False, name=None))
        visible_sources = (row for row in rows if tuple(row[key] for key in KEYS) in keys)
        csv_col.download_button(
            "Скачать CSV", marketplace_csv(visible_sources),
            file_name="marketplace_result.csv", mime="text/csv", on_click="ignore", use_container_width=True,
        )
        show_table(daily_display)


def main():
    st.set_page_config(page_title="WildZon(e) · WB и Ozon", layout="wide")
    st.session_state.setdefault("dark_mode", False)

    theme_css = ASSETS / "wildzone-theme.css"
    if theme_css.exists():
        st.html(theme_css)
    st.html(layout_and_theme_css(st.session_state["dark_mode"]))

    page, export_slot = render_header()
    with st.container(key="page_heading"):
        introduction, date_slot = st.columns([3, 1.15], vertical_alignment="center")
        introduction.title("Продажи и остатки")
    with st.container(key="filter_bar"):
        platform_slot, search_slot, advanced_slot = st.columns([1.65, 1.45, 0.75], vertical_alignment="center")
        advanced = advanced_slot.popover("Фильтры", icon=":material/tune:", use_container_width=True)
        controls = advanced.container()
        uploads = advanced.container()
    try:
        rows, _, defaults = load_inputs(uploads)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        st.error(f"Не удалось прочитать исходные данные: {error}")
        return

    available = {row["marketplace"] for row in rows}
    platform_options = ["all", *(code for code in PLATFORMS if code in available)]
    marketplace = platform_slot.radio(
        "Площадка", platform_options, horizontal=True, key="marketplace",
        format_func=lambda value: PLATFORMS.get(value, "Все площадки"), label_visibility="collapsed",
    )
    query = search_slot.text_input("Поиск товара", placeholder="Поиск товара по названию или SKU",
                                   key="search", label_visibility="collapsed")
    interval, bounds = date_filter(rows, date_slot.container(key="date_control"))
    selected, thresholds = advanced_filters(rows, defaults, controls, marketplace, bounds)
    start, end = interval
    if start is None or end is None:
        st.info("Выберите начало и конец периода.")
        return
    if start > end:
        st.error("Дата начала должна быть не позже даты окончания.")
        return
    if any(value is None for value in thresholds.values()):
        st.info("Заполните пороги аномалий.")
        return
    if thresholds["price_index_min"] >= thresholds["price_index_max"]:
        st.error("Нижняя граница индекса цен должна быть меньше верхней.")
        return

    products = matching_products(rows, query, selected)
    daily, alerts = calculate_dashboard(rows, thresholds)
    daily = select_rows(daily, interval, marketplace, products)
    alerts = select_rows(alerts, interval, marketplace, products)
    if daily.empty:
        st.info("За этот период по выбранным товарам данных нет.")
        return

    render_dashboard(page, export_slot, rows, daily, alerts, thresholds)


if __name__ == "__main__":
    main()
