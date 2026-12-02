"""Analyze an existing product CSV without opening a browser."""
import argparse
import math
from pathlib import Path

from utils.analysis import analyze


def finite_number(text):
    number = float(text)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("Нужно конечное неотрицательное число")
    return number


def main():
    parser = argparse.ArgumentParser(description="Анализ локальной выгрузки товарной ленты")
    parser.add_argument("source", type=Path, help="Исходный CSV в UTF-8")
    parser.add_argument("--output-dir", required=True, type=Path, help="Новый или пустой каталог")
    parser.add_argument("--min-price", type=finite_number)
    parser.add_argument("--max-price", type=finite_number)
    parser.add_argument("--min-rating", type=finite_number)
    parser.add_argument("--category", help="Категория из входного CSV")
    parser.add_argument("--sort-by", default="price")
    parser.add_argument("--descending", action="store_true")
    parser.add_argument("--group-by", action="append", help="Столбец для сводки; можно указать несколько раз")
    args = parser.parse_args()
    try:
        quality = analyze(args.source, args.output_dir, min_price=args.min_price, max_price=args.max_price,
                          min_rating=args.min_rating, category=args.category, sort_by=args.sort_by,
                          descending=args.descending, group_by=args.group_by)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Ошибка анализа: {exc}\n")
    print(f"Прочитано {quality['input_rows']}, удалено дублей {quality['duplicates_removed']}, "
          f"в результате {quality['output_rows']}. Файлы в {args.output_dir}")


if __name__ == "__main__":
    main()
