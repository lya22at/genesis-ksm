#!/usr/bin/env python3
"""Заказы покупателей в формате KSM: расчёт стоимости заказа по правилам организаторов.

Правила (из описания учебных образцов заказов):
- количество в м² = площадь одной детали (высота × ширина, м), округлённая до 0,01, умноженная на число экземпляров;
- сумма строки = количество × цена за м²;
- обработка кромки = периметр детали (м) × 300 тг для стекла и зеркала 4 мм или × 400 тг для 6 мм, на каждый экземпляр;
- тех вырез = 7 000 тг за услугу;
- фурнитура считается штуками по розничной цене.

Образцы заказов лежат в code/samples/zakazy_obraztsy.csv. На файлы закрытого прогона модуль не влияет.
"""
import csv, os, re
from decimal import Decimal, ROUND_HALF_UP

import core

PATH = os.path.join(core.HERE, 'samples', 'zakazy_obraztsy.csv')   # не в data_open: там файл orders* приняли бы за заказы для раскроя
EDGE = {'4': 300, '6': 400}      # тг за метр периметра по толщине стекла
CUTOUT = 7000                    # тг за один тех вырез
sp = core.sp


def _f(v):
    try:
        return float(str(v).replace(' ', '').replace(',', '.') or 0)
    except ValueError:
        return 0.0


def area_qty(h, w, pieces):
    """Количество в м²: площадь одной детали, округлённая до 0,01, на число экземпляров."""
    one = (Decimal(str(h)) * Decimal(str(w)) / Decimal(1000000)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return float(one * int(pieces))


def edge_sum(h, w, pieces, thick):
    """Обработка кромки: периметр детали в метрах × ставка × число экземпляров. Для других толщин не считается."""
    rate = EDGE.get(str(thick))
    return round(2 * (h + w) / 1000 * rate * pieces, 2) if rate else None


def rows():
    if not os.path.exists(PATH):
        return []
    with open(PATH, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def _order(lines):
    """Пересчитывает заказ по правилам и сравнивает с суммой в документе."""
    out, glass = [], None
    for r in lines:
        item, unit, pieces = r['item'], r['unit'], int(_f(r['pieces']) or 1)
        doc = _f(r['sum_tg'])
        low = item.lower()
        if unit == 'м2':
            h, w, price = _f(r['height_mm']), _f(r['width_mm']), _f(r['price_tg'])
            qty = area_qty(h, w, pieces)
            calc = round(qty * price, 2)
            how = f'{h:.0f}×{w:.0f} мм, {pieces} шт.: {str(round(qty / pieces, 2)).replace(".", ",")} м² × {pieces} = {str(qty).replace(".", ",")} м² × {sp(price)} тг'
            glass = (h, w, pieces)
            size, q = f'{h:.0f}×{w:.0f}', qty
        elif 'кромк' in low:
            thick = (re.search(r'(\d+)\s*мм', low) or [None, ''])[1]
            h, w, n = glass if glass else (0, 0, pieces)
            calc = edge_sum(h, w, pieces, thick) or 0.0
            how = f'периметр {str(round(2 * (h + w) / 1000, 3)).replace(".", ",")} м × {EDGE.get(thick, 0)} тг × {pieces} шт.' if glass else 'нет строки со стеклом'
            size, q = '', _f(r['qty'])
        elif 'вырез' in low:
            q = _f(r['qty']) or 1
            calc = CUTOUT * q
            how = f'{sp(CUTOUT)} тг × {q:.0f} усл.'
            size = ''
        else:
            price, q = _f(r['price_tg']), _f(r['qty']) or pieces
            calc = round(price * q, 2)
            how = f'{q:.0f} шт. × {sp(price)} тг'
            size = ''
        out.append({'line': int(_f(r['line'])), 'item': item, 'size': size, 'pieces': pieces, 'qty': q, 'unit': unit,
                    'sum': round(calc), 'doc': round(doc), 'ok': abs(calc - doc) < 0.51, 'how': how})
    total, doc_total = sum(x['sum'] for x in out), round(_f(lines[0]['order_total_tg']))
    first = lines[0]
    return {'no': first['order_no'], 'date': first['date'], 'manager': first['manager'],
            'customer': re.sub(r'[\d\s]+$', '', first['customer']).strip(), 'lines': out, 'total': total,
            'doc_total': doc_total, 'ok': all(x['ok'] for x in out) and abs(total - doc_total) < 1}


def all_orders():
    by = {}
    for r in rows():
        by.setdefault(r['order_no'], []).append(r)
    return [_order(v) for _, v in sorted(by.items())]


def summary():
    o = all_orders()
    return {'rows': [{k: x[k] for k in ('no', 'date', 'manager', 'customer', 'total', 'doc_total', 'ok')} | {'n': len(x['lines'])} for x in o],
            'ok': sum(1 for x in o if x['ok']), 'n': len(o)}


def order(no):
    return next((x for x in all_orders() if x['no'] == str(no).strip()), None) or {'error': 'Такого заказа в образцах нет.'}


def calc(b):
    """Расчёт новой позиции: материал из прайса, размер, число экземпляров, кромка и тех вырезы."""
    item = next((g for g in materials() if g['id'] == b.get('id')), None)
    if not item:
        raise ValueError('Выберите материал из прайса.')
    h, w, pieces = _f(b.get('height')), _f(b.get('width')), int(_f(b.get('pieces')) or 1)
    if not (0 < h <= 10000 and 0 < w <= 10000 and 0 < pieces <= 1000):
        raise ValueError('Введите высоту и ширину в миллиметрах и число экземпляров.')
    qty = area_qty(h, w, pieces)
    lines = [{'item': item['название'], 'how': f'{str(round(qty / pieces, 2)).replace(".", ",")} м² × {pieces} = {str(qty).replace(".", ",")} м² × {sp(item["цена_за_м2_тг"])} тг',
              'sum': round(qty * item['цена_за_м2_тг'])}]
    thick = (re.search(r'(\d+)\s*мм', item['название']) or [None, ''])[1]
    if b.get('edge'):
        e = edge_sum(h, w, pieces, thick)
        if e is None:
            lines.append({'item': 'Обработка кромки', 'how': 'в базе знаний есть ставка только для 4 и 6 мм: цену назовёт менеджер', 'sum': 0})
        else:
            lines.append({'item': f'Обработка кромки {thick} мм', 'how': f'периметр {str(round(2 * (h + w) / 1000, 3)).replace(".", ",")} м × {EDGE[thick]} тг × {pieces} шт.', 'sum': round(e)})
    cuts = int(_f(b.get('cutouts')))
    if cuts > 0:
        lines.append({'item': 'Тех вырез', 'how': f'{sp(CUTOUT)} тг × {cuts} усл.', 'sum': CUTOUT * cuts})
    return {'lines': lines, 'total': sum(x['sum'] for x in lines)}


def materials():
    """Материалы из прайса, у которых есть цена за м²."""
    return [x['it'] for x in core.kb().items if x['it'].get('цена_за_м2_тг')]


def answer(text):
    """Ответ на вопрос про заказ из образцов: «сколько стоит заказ 14705», «сколько стекла в позиции 1 заказа 14705»."""
    m = re.search(r'заказ\w*\s*(?:№|номер)?\s*(\d{4,6})', text.lower()) or re.search(r'№\s*(\d{4,6})', text)
    if not m:
        return None
    o = order(m.group(1))
    if 'error' in o:
        return f'Заказа {m.group(1)} в образцах нет. Уточню у менеджера.'
    p = re.search(r'позици\w*\s*(\d+)', text.lower()) or re.search(r'строк\w*\s*(\d+)', text.lower())
    if p:
        ln = next((x for x in o['lines'] if x['line'] == int(p.group(1))), None)
        if not ln:
            return f'В заказе {o["no"]} нет позиции {p.group(1)}: всего позиций {len(o["lines"])}.'
        q = f'{str(ln["qty"]).replace(".", ",")} м²' if ln['unit'] == 'м2' else f'{ln["qty"]:.0f} {ln["unit"]}.'
        return f'Заказ {o["no"]}, позиция {ln["line"]}: {ln["item"]}, количество {q}, сумма {sp(ln["sum"])} тг. Расчёт: {ln["how"]}.'
    parts = '; '.join(f'{x["item"]} {sp(x["sum"])} тг' for x in o['lines'])
    return f'Заказ {o["no"]} от {o["date"]}: {sp(o["total"])} тг. Состав: {parts}.'
