"""Offline preparation and summary of a product CSV."""
import csv
import json
from pathlib import Path
import tempfile
import warnings

import pandas as pd


PRODUCT_COLUMNS = ("title", "price", "old_price", "discount", "rating", "reviews", "url", "round", "parsed_at")
NUMERIC = ("price", "old_price", "discount", "rating", "reviews", "round")


def read_products(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        header = source.readline()
        if not header.strip():
            raise ValueError("CSV пуст или отсутствует заголовок")
        # Sniff only known separators. A single-column file is also valid.
        try:
            separator = csv.Sniffer().sniff(header, delimiters=",;\t").delimiter
        except csv.Error:
            separator = ","
        names = ["_".join(name.strip().casefold().split()) for name in next(csv.reader([header], delimiter=separator))]
    if not all(names) or len(names) != len(set(names)):
        raise ValueError("Заголовки столбцов должны быть непустыми и уникальными после нормализации")
    if not {"url", "title"}.intersection(names):
        raise ValueError("Нужен хотя бы один столбец title или url")
    if "price_change_rub" in names:
        raise ValueError("Имя price_change_rub зарезервировано для вычисляемого поля")
    with warnings.catch_warnings():
        warnings.simplefilter("error", pd.errors.ParserWarning)
        try:
            return pd.read_csv(path, encoding="utf-8-sig", sep=separator, header=0, names=names,
                               dtype="string", keep_default_na=False, index_col=False)
        except pd.errors.ParserWarning as error:
            raise ValueError("Ширина строки CSV отличается от заголовка") from error


def numbers(series, column):
    text = series
    if column in ("price", "old_price"):
        text = text.str.replace(r"(?i)\s*(?:₽|руб\.?|rub)$", "", regex=True)
    if column == "discount":
        text = text.str.replace(r"\s*%$", "", regex=True).str.replace(r"^[−-]", "", regex=True)
    pattern = r"(?:[0-9]+|[0-9]{1,3}(?: [0-9]{3})+)"
    if column not in ("round", "reviews"):
        pattern += r"(?:[.,][0-9]{1,2})?"
    text = text.where(text.str.fullmatch(pattern))
    values = pd.to_numeric(text.str.replace(" ", "").str.replace(",", "."), errors="coerce")
    if column in ("round", "reviews"):
        return values.where(values.between(int(column == "round"), 2**53 - 1)).astype("Int64")
    if column == "rating":
        values = values.where(values.le(5))
    if column == "discount":
        values = values.where(values.le(100))
    return values.astype("Float64")


def prepare(raw):
    frame = raw.copy()
    missing_columns = [name for name in PRODUCT_COLUMNS if name not in frame]
    for name in missing_columns:
        frame[name] = pd.Series(pd.NA, dtype="string", index=frame.index)
    for name in frame:
        text = frame[name].astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
        frame[name] = text.mask(text.isin(["", "—", "–", "-"]))
    missing = frame.isna().sum().to_dict()
    invalid = {}
    for name in (*NUMERIC, "parsed_at"):
        before = frame[name]
        if name == "parsed_at":
            # The collector records local wall time without a time zone.
            local_time = before.where(before.str.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[ T][0-9]{2}:[0-9]{2}(?::[0-9]{2})?)?"))
            frame[name] = pd.to_datetime(local_time, format="ISO8601", errors="coerce")
        else:
            frame[name] = numbers(before, name)
        invalid[name] = int((before.notna() & frame[name].isna()).sum())

    urls = frame["url"]
    ids = urls.str.extract(r"(?i)^(?:https?://(?:www\.)?ozon\.ru)?/product/(?:[^/?#]*-)?([0-9]+)/?(?:[?#].*)?$", expand=False)
    key = urls.where(ids.isna(), "https://www.ozon.ru/product/" + ids + "/")
    frame["url"] = key
    # Keep the latest dated observation. For equal/unknown times keep the last input row.
    ordered = frame.sort_values("parsed_at", kind="stable", na_position="first")
    duplicates = ordered["url"].notna() & ordered["url"].duplicated(keep="last")
    cleaned = frame.drop(index=ordered.index[duplicates]).copy()
    cleaned["price_change_rub"] = cleaned["price"] - cleaned["old_price"]
    quality = {
        "input_rows": len(raw), "missing_columns": missing_columns, "missing_input": missing,
        "invalid_input": invalid, "duplicates_removed": int(duplicates.sum()), "unique_rows": len(cleaned),
        "rows_without_url": int(cleaned["url"].isna().sum()),
        "current_price_above_old": int(cleaned["price_change_rub"].gt(0).sum()),
    }
    return cleaned, quality


def summarize(products, group_by):
    stats = products[list(NUMERIC) + ["price_change_rub"]].astype("float64").describe().T
    stats.index.name = "field"
    groups = []
    for field in group_by:
        grouped = products.groupby(field, dropna=False, sort=True).agg(
            products=("price", "size"), priced=("price", "count"), min_price=("price", "min"),
            median_price=("price", "median"), mean_price=("price", "mean"), max_price=("price", "max"))
        grouped.index.name = "value"
        groups.append(grouped.reset_index().assign(field=field))
    columns = ["field", "value", "products", "priced", "min_price", "median_price", "mean_price", "max_price"]
    table = pd.concat(groups, ignore_index=True) if groups else pd.DataFrame(columns=columns)
    return stats.reset_index(), table[columns]


def export_tables(directory, tables, quality):
    # Protect spreadsheet text cells starting with formula markers.
    safe = {}
    for name, table in tables.items():
        view = table.copy()
        for column in view.select_dtypes(include=["string", "object"]):
            strings = view[column].astype("string")
            view[column] = view[column].mask(strings.str.match(r"^[=+@-]", na=False), "'" + strings)
        view.columns = ["'" + c if c.startswith(("=", "+", "-", "@")) else c for c in view.columns]
        safe[name] = view
    for name, table in safe.items():
        table.to_csv(directory / f"{name}.csv", index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(directory / "products.xlsx", engine="openpyxl") as writer:
        for name, table in safe.items():
            table.to_excel(writer, sheet_name=name, index=False)
    (directory / "quality.json").write_text(json.dumps(quality, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def analyze(source, output, *, min_price=None, max_price=None, min_rating=None, category=None,
            sort_by="price", descending=False, group_by=None):
    if min_price is not None and max_price is not None and min_price > max_price:
        raise ValueError("Минимальная цена превышает максимальную")
    output = Path(output)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Выберите новый или пустой каталог результатов")
    products, quality = prepare(read_products(source))
    fields = list(dict.fromkeys(group_by)) if group_by is not None else [f for f in ("category", "brand") if f in products]
    required = [sort_by, *fields] + (["category"] if category is not None else [])
    for name in required:
        if name not in products:
            raise ValueError(f"В таблице отсутствует столбец {name}")
    for name, lower, upper in (("price", min_price, max_price), ("rating", min_rating, None)):
        if lower is not None:
            products = products.loc[products[name].ge(lower)]
        if upper is not None:
            products = products.loc[products[name].le(upper)]
    if category is not None:
        products = products.loc[products["category"].str.casefold().eq(category.strip().casefold())]
    products = products.sort_values(sort_by, ascending=not descending, na_position="last", kind="stable")
    quality.update(filtered_out=quality["unique_rows"] - len(products), output_rows=len(products),
                   missing_output=products.isna().sum().to_dict())
    stats, groups = summarize(products, fields)
    # Publish all five results together, keeping the input and existing runs intact.
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        run = Path(temp) / "result"
        run.mkdir()
        export_tables(run, {"cleaned": products, "statistics": stats, "groups": groups}, quality)
        if output.is_dir():
            output.rmdir()  # succeeds only if still empty
        run.rename(output)
    return quality
