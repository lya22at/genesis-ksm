#!/usr/bin/env python3
"""Переходник между программой и salecards.py.

Остальная программа хранит склад, материалы и покупателей как строки таблиц (словари),
а salecards.py работает со своими проверенными записями. Здесь строки переводятся в эти записи.
Строка с ошибкой не останавливает работу: она пропускается, причина попадает в WARNINGS.
Так карточки создаются всегда, даже если в одном из файлов есть плохая строка.
"""
import salecards as sc

WARNINGS = []


def _one(fn, row, *args):
    """Разбор одной строки; None, если строка не прошла проверку."""
    try:
        # в короткой строке csv недостающие поля приходят как None: считаем их пустыми
        row = {k: (v if isinstance(v, str) else '') for k, v in row.items() if isinstance(k, str)}
        res = fn([('строка', row)], *args)
    except Exception as e:
        WARNINGS.append(str(e))
        return None
    return res


def materials(mats):
    out = {}
    for m in mats:
        r = _one(sc.parse_materials, m)
        if r:
            out.update(r)
    return out


def remnant(s, M):
    r = _one(sc.parse_stock, s, M)
    return r[0] if r else None


def buyers(rows):
    """Город в запись не передаём: в файле карточек название фирмы должно совпадать с buyers_top50.csv буква в букву."""
    out = []
    for b in rows:
        r = _one(sc.parse_buyers, dict(b, city=''), WARNINGS)
        if r:
            out += r
    return out


def price_of(s, mats_by_id):
    """Как раньше: (цена остатка, стоимость нового куска, доля). s и материалы приходят строками таблиц."""
    M = materials([mats_by_id[s['material_id']]]) if s.get('material_id') in mats_by_id else {}
    r = remnant(s, M) if M else None
    if r is None:
        return 0, 0.0, 0.0
    price, new, pct = sc.price_of(r, M[r.material_key])
    return price, float(new), float(pct)


def make_cards(stock, mats, used_ids, buyer_rows, n=5):
    del WARNINGS[:]
    M = materials(mats)
    rs = [r for r in (remnant(s, M) for s in stock) if r is not None]
    used = {sc.id_key(x) for x in used_ids}
    return sc.make_cards(rs, M, used, buyers(buyer_rows), WARNINGS, n=n)


def write_cards(cards, path):
    sc.write_cards(cards, path, force=True)
