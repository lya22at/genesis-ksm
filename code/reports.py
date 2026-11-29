#!/usr/bin/env python3
"""Отчёты для руководителя: продажи по менеджерам, видам товара, каналам и типам клиентов,
динамика по неделям и склад по видам стекла.

Считается по файлу заявок и файлу склада. Только показ на экране: на файлы закрытого прогона модуль не влияет.
В файле заявок есть только группа товара (зеркала, стекло, калёное, рифлёное, фурнитура),
поэтому продажи показаны по группам, а точные виды стекла (толщина, цвет) показаны по складу.
"""


def _num(r, col):
    try:
        return float(r.get(col) or 0)
    except ValueError:
        return 0.0


def _line(name, a, total_money, has):
    n = len(a)
    sold = [r for r in a if r.get('продано') == '1'] if has['sold'] else a
    money = sum(_num(r, 'сумма_тг') for r in sold)
    pct = lambda col: round(100 * sum(_num(r, col) for r in a) / n, 1) if n and has[col] else None
    return {'name': name, 'n': n, 'sold': len(sold) if has['sold'] else None,
            'conv': round(100 * len(sold) / n, 1) if n and has['sold'] else None,
            'money': round(money), 'share': round(100 * money / total_money, 1) if total_money else 0,
            'check': round(money / len(sold)) if sold else 0,
            'ret': pct('вернулся_за_60_дней'), 'compl': pct('жалоба'), 'disc': pct('скидка'),
            'resp': round(sum(_num(r, 'ответ_через_мин') for r in a) / n, 1) if n and has['ответ_через_мин'] else None}


def _by(apps, col, total_money, has):
    names = sorted({r.get(col, '') for r in apps})
    rows = [_line(x or 'не указано', [r for r in apps if r.get(col, '') == x], total_money, has) for x in names]
    return sorted(rows, key=lambda x: (-x['money'], x['name']))


def sales(apps, days=0, manager=''):
    """Продажи за период. days=0: всё время; иначе последние days дней по колонке «день_года»."""
    if not apps:
        return {'empty': 'Файл заявок не загружен.'}
    head = apps[0]
    has = {'sold': 'продано' in head, 'вернулся_за_60_дней': 'вернулся_за_60_дней' in head, 'жалоба': 'жалоба' in head,
           'скидка': 'скидка' in head, 'ответ_через_мин': 'ответ_через_мин' in head}
    managers = sorted({r.get('manager', '') for r in apps})
    day = lambda r: int(_num(r, 'день_года'))
    last = max(day(r) for r in apps)
    rows = [r for r in apps if (not days or day(r) > last - days) and (not manager or r.get('manager') == manager)]
    if not rows:
        return {'empty': 'За этот период заявок нет.', 'managers': managers, 'last_day': last}
    sold_all = [r for r in rows if r.get('продано') == '1'] if has['sold'] else rows
    total_money = sum(_num(r, 'сумма_тг') for r in sold_all)
    first = min(day(r) for r in rows)
    weeks = []
    for w in range(first // 7, last // 7 + 1):
        a = [r for r in rows if day(r) // 7 == w]
        s = [r for r in a if r.get('продано') == '1'] if has['sold'] else a
        weeks.append({'name': f'дни {w * 7}–{w * 7 + 6}', 'n': len(a), 'sold': len(s), 'money': round(sum(_num(r, 'сумма_тг') for r in s))})
    groups = sorted({r.get('группа_товара', '') for r in rows})
    cross = []
    for m in sorted({r.get('manager', '') for r in rows}):
        line = {'name': m}
        for g in groups:
            line[g] = round(sum(_num(r, 'сумма_тг') for r in sold_all if r.get('manager') == m and r.get('группа_товара') == g))
        cross.append(line)
    return {'total': _line('Всего', rows, total_money, has), 'has_sold': has['sold'], 'managers': managers, 'last_day': last,
            'period': [first, last], 'by_manager': _by(rows, 'manager', total_money, has),
            'by_group': _by(rows, 'группа_товара', total_money, has), 'by_channel': _by(rows, 'канал', total_money, has),
            'by_type': _by(rows, 'тип_клиента', total_money, has), 'weeks': weeks, 'groups': groups, 'cross': cross}


def stock(stock_rows, mats, used_ids=None):
    """Склад по видам стекла: сколько кусков, площадь, цена как нового, дефекты, давность, занятость в заказах."""
    M = {m['material_id']: m for m in mats}
    out = []
    for mid in sorted({r['material_id'] for r in stock_rows}):
        a = [r for r in stock_rows if r['material_id'] == mid]
        area = sum(_num(r, 'длина_мм') * _num(r, 'ширина_мм') for r in a) / 1e6
        price = _num(M.get(mid, {}), 'цена_нового_стекла_тг_за_м2')
        out.append({'name': M[mid]['название'] if mid in M else mid, 'n': len(a), 'area': round(area, 1), 'money': round(area * price),
                    'defect': sum(1 for r in a if r.get('дефект') == '1'),
                    'age': round(sum(_num(r, 'возраст_дней') for r in a) / len(a)),
                    'old': sum(1 for r in a if _num(r, 'возраст_дней') > 365),
                    'used': sum(1 for r in a if r['remnant_id'] in used_ids) if used_ids is not None else None})
    return sorted(out, key=lambda x: (-x['money'], x['name']))
