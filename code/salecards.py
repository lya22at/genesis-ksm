#!/usr/bin/env python3
"""Карточки продажи остатков, которые не пошли в раскрой.

Запуск: python3 salecards.py stock.csv materials.csv solution.csv buyers_top50.csv sale_cards.csv
        [--count 5] [--city Астана] [--force]
Цена: доля от стоимости такого же куска нового стекла (площадь × цена за м² из materials.csv).
  60 % базовая; 50 %, если остаток лежит больше 180 дней или возраст не указан; 40 %, если больше года;
  ещё минус 10 пунктов за дефект или если наличие дефекта не указано.
  Итог всегда в пределах 35-65 % (по условию кейса 30-70 %).
Любая ошибка во входных данных останавливает работу с указанием файла и строки:
лучше не выпустить карточки, чем выпустить карточки с неверной ценой или состоянием стекла.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import stat
import sys
import tempfile
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional, Sequence, Set, Tuple

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ROWS = 200_000
MAX_FIELD_CHARS = 4096
MAX_SIDE_MM = 20_000
MAX_AGE_DAYS = 36_500
MAX_PRICE_PER_M2 = Decimal('100000000')
MAX_SCORE = Decimal('1000')
MAX_CARDS = 1000
PER_MATERIAL = 2

INT_RE = re.compile(r'\d{1,9}', re.ASCII)
DEC_RE = re.compile(r'\d{1,12}(?:[.,]\d{1,6})?', re.ASCII)
UNSAFE_CHARS_RE = re.compile(r'[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]')
TOKEN_SPLIT_RE = re.compile(r'[-_.\s]+')
FORMULA_PREFIXES = ('=', '+', '-', '@', '＝', '＋', '－', '＠')
TRUE_VALUES = {'1', 'да', 'yes', 'true'}
FALSE_VALUES = {'0', 'нет', 'no', 'false'}
OUTPUT_COLUMNS = ['remnant_id', 'title', 'price_tg', 'description', 'target_buyer', 'top3_buyers']

# Категории во втором поле должны совпадать с колонкой category в buyers_top50.csv:
# мебельная фабрика, окна и двери, дизайн-студия, магазин, строительная компания, другое (багетные мастерские).
PROFILE = {
    'mirror': ('мебельные фабрики (вставки в шкафы-купе, прихожие), багетные мастерские и дизайн-студии',
               ['мебельная фабрика', 'другое', 'дизайн-студия']),
    'clear-4': ('мебельные фабрики и багетные мастерские: полки, фасады, стекло в рамы',
                ['мебельная фабрика', 'другое', 'магазин']),
    'clear-6': ('производители и салоны мебели: полки, столешницы, витрины',
                ['мебельная фабрика', 'магазин', 'дизайн-студия']),
    'clear-8': ('производители перегородок, столешниц и торгового оборудования',
                ['окна и двери', 'строительная компания', 'мебельная фабрика']),
    'grey': ('дизайн-студии и производители мебели: фасады, столешницы, декоративные вставки',
             ['дизайн-студия', 'мебельная фабрика', 'магазин']),
    'bronze': ('дизайн-студии и производители мебели: декоративные перегородки, полки, фасады',
               ['дизайн-студия', 'мебельная фабрика', 'строительная компания']),
    'temp': ('компании по окнам, дверям и душевым ограждениям, которым подходит готовый размер (калёное стекло не режется)',
             ['окна и двери', 'строительная компания', 'мебельная фабрика']),
}
DEFAULT_PROFILE = ('мебельные фабрики и дизайн-студии', ['мебельная фабрика', 'дизайн-студия'])
TEMPERED_TOKENS = {'temp', 'tempered', 'закал', 'закалённое', 'закаленное'}


class InputError(Exception):
    pass


@dataclass(frozen=True)
class Material:
    material_id: str
    name: str
    price_m2: Decimal
    tempered: Optional[bool]


@dataclass(frozen=True)
class Remnant:
    remnant_id: str
    key: str
    material_key: str
    length: int
    width: int
    age: Optional[int]
    defect: Optional[bool]
    place: str


@dataclass(frozen=True)
class Buyer:
    name: str
    city: str
    category: str
    url: str
    score: Decimal


Row = Tuple[str, Dict[str, str]]


def id_key(value: str) -> str:
    return value.strip().casefold()


def read_table(path: str, required: Sequence[str], allow_empty: bool = False) -> List[Row]:
    try:
        f = open(path, encoding='utf-8-sig', newline='')
    except OSError as e:
        raise InputError(f'{path}: не удалось открыть ({e.strerror})') from None
    rows: List[Row] = []
    with f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise InputError(f'{path}: это не обычный файл')
        if st.st_size > MAX_FILE_BYTES:
            raise InputError(f'{path}: файл больше {MAX_FILE_BYTES // (1024 * 1024)} МБ')
        old_limit = csv.field_size_limit(MAX_FIELD_CHARS)
        reader = csv.reader(f, strict=True)
        try:
            header = next(reader, None)
            if header is None:
                raise InputError(f'{path}: файл пуст')
            names = [h.strip() for h in header]
            seen: Set[str] = set()
            for name in names:
                if name and name in seen:
                    raise InputError(f'{path}: колонка «{name}» повторяется в заголовке')
                seen.add(name)
            missing = [c for c in required if c not in seen]
            if missing:
                raise InputError(f'{path}: нет обязательных колонок: {", ".join(missing)}')
            for raw in reader:
                if not any(cell.strip() for cell in raw):
                    continue
                where = f'{path}, строка {reader.line_num}'
                if len(rows) >= MAX_ROWS:
                    raise InputError(f'{path}: больше {MAX_ROWS} строк')
                if len(raw) != len(names):
                    raise InputError(f'{where}: ожидалось полей {len(names)}, найдено {len(raw)}')
                rows.append((where, {n: v.strip() for n, v in zip(names, raw) if n}))
        except csv.Error as e:
            raise InputError(f'{path}, строка {reader.line_num}: некорректный CSV ({e})') from None
        except UnicodeDecodeError:
            raise InputError(f'{path}: файл не в кодировке UTF-8') from None
        finally:
            csv.field_size_limit(old_limit)
    if not rows and not allow_empty:
        raise InputError(f'{path}: нет строк с данными')
    return rows


def text(row: Dict[str, str], col: str, where: str, required: bool = True) -> str:
    value = row.get(col, '')
    if UNSAFE_CHARS_RE.search(value):
        raise InputError(f'{where}: поле {col} содержит управляющие или невидимые символы')
    if required and not value:
        raise InputError(f'{where}: пустое поле {col}')
    return value


def parse_int(value: str, col: str, where: str, lo: int, hi: int) -> int:
    if not INT_RE.fullmatch(value):
        raise InputError(f'{where}: {col} должно быть целым числом, получено «{value[:40]}»')
    n = int(value)
    if not lo <= n <= hi:
        raise InputError(f'{where}: {col}={n} вне допустимого диапазона {lo}..{hi}')
    return n


def parse_decimal(value: str, col: str, where: str, hi: Decimal, positive: bool) -> Decimal:
    if not DEC_RE.fullmatch(value):
        raise InputError(f'{where}: {col} должно быть неотрицательным числом, получено «{value[:40]}»')
    d = Decimal(value.replace(',', '.'))
    if (positive and d <= 0) or d > hi:
        bound = f'больше 0 и не больше {hi}' if positive else f'от 0 до {hi}'
        raise InputError(f'{where}: {col}={d} должно быть {bound}')
    return d


def parse_flag(value: str, col: str, where: str) -> Optional[bool]:
    v = value.casefold()
    if not v:
        return None
    if v in TRUE_VALUES:
        return True
    if v in FALSE_VALUES:
        return False
    raise InputError(f'{where}: {col} должно быть 1/0 (да/нет), получено «{value[:40]}»')


def parse_materials(rows: List[Row]) -> Dict[str, Material]:
    out: Dict[str, Material] = {}
    for where, row in rows:
        mid = text(row, 'material_id', where)
        key = id_key(mid)
        if key in out:
            raise InputError(f'{where}: material_id «{mid}» встречается повторно')
        out[key] = Material(
            material_id=mid,
            name=text(row, 'название', where),
            price_m2=parse_decimal(row['цена_нового_стекла_тг_за_м2'], 'цена_нового_стекла_тг_за_м2',
                                   where, MAX_PRICE_PER_M2, positive=True),
            tempered=parse_flag(text(row, 'закалённое', where, required=False), 'закалённое', where),
        )
    return out


def parse_stock(rows: List[Row], materials: Dict[str, Material]) -> List[Remnant]:
    out: List[Remnant] = []
    seen: Set[str] = set()
    for where, row in rows:
        rid = text(row, 'remnant_id', where)
        key = id_key(rid)
        if key in seen:
            raise InputError(f'{where}: remnant_id «{rid}» встречается повторно')
        seen.add(key)
        mid = text(row, 'material_id', where)
        if id_key(mid) not in materials:
            raise InputError(f'{where}: материала «{mid}» нет в materials.csv')
        age_raw = text(row, 'возраст_дней', where, required=False)
        out.append(Remnant(
            remnant_id=rid,
            key=key,
            material_key=id_key(mid),
            length=parse_int(row['длина_мм'], 'длина_мм', where, 1, MAX_SIDE_MM),
            width=parse_int(row['ширина_мм'], 'ширина_мм', where, 1, MAX_SIDE_MM),
            age=parse_int(age_raw, 'возраст_дней', where, 0, MAX_AGE_DAYS) if age_raw else None,
            defect=parse_flag(text(row, 'дефект', where, required=False), 'дефект', where),
            place=text(row, 'место', where, required=False),
        ))
    return out


def parse_used(rows: List[Row], stock_keys: Set[str], warnings: List[str]) -> Set[str]:
    used: Set[str] = set()
    for where, row in rows:
        rid = text(row, 'remnant_id', where)
        key = id_key(rid)
        if key == 'new':
            continue
        if key not in stock_keys:
            warnings.append(f'{where}: остатка «{rid}» нет в stock.csv')
        used.add(key)
    return used


def parse_buyers(rows: List[Row], warnings: List[str]) -> List[Buyer]:
    by_key: Dict[Tuple[str, ...], Buyer] = {}
    for where, row in rows:
        name = text(row, 'name', where)
        if ';' in name:
            raise InputError(f'{where}: в имени покупателя нельзя использовать «;» (это разделитель списка)')
        buyer = Buyer(
            name=name,
            city=text(row, 'city', where, required=False),
            category=text(row, 'category', where),
            url=text(row, 'url', where, required=False),
            score=parse_decimal(row['score'], 'score', where, MAX_SCORE, positive=False),
        )
        key = (buyer.url.casefold(),) if buyer.url else (name.casefold(), buyer.city.casefold())
        prev = by_key.get(key)
        if prev is not None:
            warnings.append(f'{where}: покупатель «{name}» повторяется, оставлен вариант с большим score')
            if prev.score >= buyer.score:
                continue
        by_key[key] = buyer
    return list(by_key.values())


def profile(material: Material, warnings: List[str]) -> Tuple[str, List[str]]:
    mid = material.material_id.casefold()
    looks_tempered = bool(TEMPERED_TOKENS & set(TOKEN_SPLIT_RE.split(mid)))
    if material.tempered is False and looks_tempered:
        warnings.append(f'материал «{material.material_id}» помечен незакалённым, но по названию закалённый; '
                        'считаю закалённым, проверьте materials.csv')
    if material.tempered or looks_tempered:
        return PROFILE['temp']
    for k in sorted(PROFILE, key=len, reverse=True):
        if k != 'temp' and (mid == k or mid.startswith(k + '-') or mid.startswith(k + '_')):
            return PROFILE[k]
    warnings.append(f'для материала «{material.material_id}» нет профиля покупателей, использован общий')
    return DEFAULT_PROFILE


def price_of(r: Remnant, m: Material) -> Tuple[int, Decimal, Decimal]:
    """(цена остатка, стоимость нового куска, доля)"""
    new = Decimal(r.length) * Decimal(r.width) / Decimal(1_000_000) * m.price_m2
    if r.age is None:
        pct = Decimal('0.5')
    else:
        pct = Decimal('0.6') if r.age <= 180 else Decimal('0.5') if r.age <= 365 else Decimal('0.4')
    if r.defect is not False:
        pct -= Decimal('0.1')
    pct = min(Decimal('0.65'), max(Decimal('0.35'), pct))
    price = int((new * pct / 100).quantize(Decimal(1), ROUND_HALF_UP)) * 100
    if not (Decimal('0.31') * new <= price <= Decimal('0.69') * new):
        price = int((new * pct).quantize(Decimal(1), ROUND_HALF_UP))
    return price, new, pct


def buyer_label(b: Buyer) -> str:
    return f'{b.name} ({b.city})' if b.city else b.name


def top_buyers(buyers: List[Buyer], cats: List[str], n: int = 3, city: Optional[str] = None) -> List[str]:
    pool = [b for b in buyers if b.category in cats
            and (city is None or b.city.casefold() == city.casefold())]
    pool.sort(key=lambda b: (-b.score, b.name.casefold(), b.city.casefold()))
    chosen: List[Buyer] = []
    for c in cats:
        best = next((b for b in pool if b.category == c and b not in chosen), None)
        if best is not None:
            chosen.append(best)
    for b in pool:
        if len(chosen) >= n:
            break
        if b not in chosen:
            chosen.append(b)
    return [buyer_label(b) for b in chosen[:n]]


def fmt_money(x) -> str:
    return f'{int(Decimal(x).quantize(Decimal(1), ROUND_HALF_UP)):,}'.replace(',', ' ')


def make_cards(stock: List[Remnant], materials: Dict[str, Material], used: Set[str], buyers: List[Buyer],
               warnings: List[str], n: int = 5, city: Optional[str] = None) -> List[dict]:
    priced = []
    for r in stock:
        if r.key in used:
            continue
        m = materials[r.material_key]
        price, new, pct = price_of(r, m)
        if price <= 0:
            warnings.append(f'остаток «{r.remnant_id}» слишком дешёвый для карточки (цена округляется до 0)')
            continue
        priced.append((r, m, price, new))
    # самые дорогие остатки, не больше двух одного материала: карточки разные и понятные
    priced.sort(key=lambda t: (-t[3], t[0].key))
    chosen, per = [], {}
    for item in priced:
        mk = item[0].material_key
        if per.get(mk, 0) >= PER_MATERIAL:
            continue
        chosen.append(item)
        per[mk] = per.get(mk, 0) + 1
        if len(chosen) == n:
            break
    for item in priced:           # не набралось: добираем самые дорогие без ограничения на материал
        if len(chosen) >= n:
            break
        if item not in chosen:
            chosen.append(item)
    if len(chosen) < n:
        warnings.append(f'получилось карточек {len(chosen)} из {n}: свободных остатков мало')

    cards = []
    for r, m, price, new in chosen:
        area = (Decimal(r.length) * Decimal(r.width) / Decimal(1_000_000)).quantize(Decimal('0.01'), ROUND_HALF_UP)
        who, cats = profile(m, warnings)
        if r.defect is True:
            state = ' Есть дефект (скол или трещина), учтён в цене.'
        elif r.defect is False:
            state = ' Без дефектов.'
        else:
            state = ' Наличие дефектов не проверено: осмотрите перед продажей; цена снижена как за дефект.'
        if r.age is None:
            state += ' Срок хранения не указан.'
        place = f' Место: {r.place}.' if r.place else ''
        share = int((Decimal(100) * price / new).quantize(Decimal(1), ROUND_HALF_UP))
        top3 = top_buyers(buyers, cats, city=city)
        if not top3:
            warnings.append(f'для остатка «{r.remnant_id}» нет подходящих покупателей'
                            + (f' в городе «{city}»' if city else ''))
        desc = (f"{m.name}, остаток {r.length}×{r.width} мм ({str(area).replace('.', ',')} м²).{place}{state} "
                f"Новый кусок такого размера стоит {fmt_money(new)} тг, цена остатка {fmt_money(price)} тг "
                f"({share} % от нового). Кому подойдёт: {who}.")
        cards.append({'remnant_id': r.remnant_id, 'title': f'{m.name}, остаток {r.length}×{r.width} мм',
                      'price_tg': price, 'description': desc, 'target_buyer': who,
                      'top3_buyers': ';'.join(top3), '_new': int(new.quantize(Decimal(1), ROUND_HALF_UP)),
                      '_pct': share})
    return cards


def safe_cell(value):
    """Не даёт Excel/LibreOffice/Google Sheets принять текст за формулу."""
    if isinstance(value, str) and value.lstrip().startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def looks_like_output(path: str) -> bool:
    try:
        with open(path, encoding='utf-8-sig', errors='replace', newline='') as f:
            first = f.readline(4096)
    except OSError:
        return False
    return first == '' or first.rstrip('\r\n') == ','.join(OUTPUT_COLUMNS)


def same_file(a: str, b: str) -> bool:
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def write_cards(cards: List[dict], path: str, inputs: Sequence[str] = (), force: bool = False) -> None:
    for p in inputs:
        if same_file(path, p):
            raise InputError(f'{path}: файл результата совпадает с входным файлом {p}')
    if os.path.lexists(path):
        if os.path.isdir(path):
            raise InputError(f'{path}: это папка')
        if not force and not looks_like_output(path):
            raise InputError(f'{path}: файл уже есть и не похож на результат salecards; '
                             'чтобы перезаписать, добавьте --force')
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix='.salecards-', suffix='.csv.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS, extrasaction='ignore')
            w.writeheader()
            for card in cards:
                w.writerow({k: safe_cell(v) for k, v in card.items()})
            f.flush()
            os.fsync(f.fileno())
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except OSError:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def card_count(value: str) -> int:
    n = int(value)
    if not 1 <= n <= MAX_CARDS:
        raise argparse.ArgumentTypeError(f'от 1 до {MAX_CARDS}')
    return n


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('stock')
    parser.add_argument('materials')
    parser.add_argument('solution')
    parser.add_argument('buyers')
    parser.add_argument('output')
    parser.add_argument('--count', type=card_count, default=5, help='сколько карточек сделать (по умолчанию 5)')
    parser.add_argument('--city', help='рекомендовать покупателей только из этого города')
    parser.add_argument('--force', action='store_true', help='перезаписать файл результата, даже если он чужой')
    args = parser.parse_args(argv)

    warnings: List[str] = []
    try:
        materials = parse_materials(read_table(args.materials, ['material_id', 'название', 'цена_нового_стекла_тг_за_м2']))
        stock = parse_stock(read_table(args.stock, ['remnant_id', 'material_id', 'длина_мм', 'ширина_мм']), materials)
        used = parse_used(read_table(args.solution, ['remnant_id'], allow_empty=True),
                          {r.key for r in stock}, warnings)
        buyers = parse_buyers(read_table(args.buyers, ['name', 'category', 'score']), warnings)
        cards = make_cards(stock, materials, used, buyers, warnings, n=args.count, city=args.city)
        write_cards(cards, args.output, inputs=[args.stock, args.materials, args.solution, args.buyers],
                    force=args.force)
    except InputError as e:
        print(f'ошибка: {e}', file=sys.stderr)
        return 2
    except OSError as e:
        print(f'ошибка записи: {e}', file=sys.stderr)
        return 1
    for w in dict.fromkeys(warnings):
        print(f'предупреждение: {w}', file=sys.stderr)
    print('карточек:', len(cards), '->', args.output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
