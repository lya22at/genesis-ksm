#!/usr/bin/env python3
"""Контроль качества: найти ответы менеджера с ошибкой в цене.

Запуск: python3 dialogs.py ksm_knowledge_base.json dialogs.csv verdicts.csv
Товар определяется по вопросу клиента, цена из ответа менеджера сравнивается с базой знаний.
"""
import csv, re, sys
from assistant import KB, toks, norm, find_dims, SHEETS


def manager_prices(text, name):
    t = norm(text).replace(norm(name), ' ')
    out = []
    for m in re.finditer(r'(\d[\d  ]*(?:[.,]\d+)?)\s*(?:тг|₸|тенге|тңг)', t):
        out.append(float(re.sub(r'[  ]', '', m.group(1)).replace(',', '.')))
    return out


def check(kb, client, manager):
    """Возвращает (verdict, correct, item)."""
    qt = toks(client)
    found = kb.match(qt)
    if not found and {'зеркал', '4', 'мм'} <= set(qt):
        found = [x for x in kb.items if x['it']['id'].startswith('zerkalo-4-list')]
    if not found:
        return 'OK', '', ''
    n = norm(client)
    dims = [d for d in find_dims(client) if (int(d[0]), int(d[1])) not in SHEETS]
    valid = []       # допустимые цены в порядке приоритета
    for x in found:
        it = x['it']
        if it['вид'] == 'hardware':
            r, o = it.get('цена_розница_тг'), it.get('цена_от_100_шт_тг')
            # верной считается одна цена: оптовая, если клиент спросил про опт, иначе розничная
            first, second = (o, r) if re.search(r'от\s*100|оптом|опт\b', n) else (r, o)
            valid += [first if first is not None else second]
        else:
            pm, ps = it.get('цена_за_м2_тг'), it.get('цена_листа_тг')
            if dims and pm is not None:
                valid += [round(dims[0][0] * dims[0][1] / 1e6 * pm)]
            elif qt.count('лист') > x['toks'].count('лист'):
                valid += [ps, pm]
            else:
                valid += [pm, ps]
    valid = [v for v in valid if v is not None]
    name = found[0]['it']['название']
    said = manager_prices(manager, name)
    if not valid or not said:
        return 'OK', '', name
    price = said[-1]
    if any(abs(price - v) <= 0.5 for v in valid):
        return 'OK', int(price), name
    return 'ERROR', int(valid[0]), name


def run(kb_path, d_path, out_path, log=print):
    kb = KB(kb_path)
    with open(d_path, encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    res = []
    with open(out_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['id', 'verdict', 'correct'])
        for r in rows:
            try:
                v, c, item = check(kb, r.get('client') or '', r.get('manager') or '')
            except Exception:
                v, c, item = 'OK', '', ''       # непонятная строка: ошибку в цене не утверждаем
            w.writerow([r.get('id', ''), v, c])
            res.append((r, v, c, item))
    if log:
        log(f'диалогов {len(rows)}; с ошибкой в цене {sum(1 for x in res if x[1] == "ERROR")}')
    return res


if __name__ == '__main__':
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    run(*sys.argv[1:4])
