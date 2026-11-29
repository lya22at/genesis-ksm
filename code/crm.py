#!/usr/bin/env python3
"""Напоминания: какие 25 заявок выбрать, чтобы клиент с наибольшей вероятностью вернулся за 60 дней.

Запуск: python3 crm.py applications_open.csv applications_closed.csv picks.csv
Модель: логистическая регрессия, обученная на открытых заявках (700 строк с меткой
«вернулся_за_60_дней»). Только стандартная библиотека. Признаки и веса печатаются,
поэтому менеджер видит, почему выбран клиент.
"""
import csv, math, sys

CATS = ['manager', 'группа_товара', 'канал', 'тип_клиента']
NUMS = ['прошлых_заявок', 'дней_с_последнего_контакта', 'жалоба', 'доставка', 'скидка', 'сумма_тг', 'день_года']


def rd(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def feats(r):
    f = {}
    for c in CATS:
        f[f'{c}={r[c]}'] = 1.0
    n = int(r['прошлых_заявок'])
    f['прошлых_заявок'] = min(n, 6) / 6
    f['прошлых_заявок>=3'] = 1.0 if n >= 3 else 0.0
    f['новый клиент'] = 1.0 if n == 0 else 0.0
    f['дней_с_последнего_контакта'] = min(int(r['дней_с_последнего_контакта']), 200) / 200
    f['жалоба'] = float(r['жалоба'])
    f['доставка'] = float(r['доставка'])
    f['скидка'] = float(r['скидка'])
    f['сумма (лог)'] = math.log10(max(1.0, float(r['сумма_тг']))) / 6
    if r.get('продано', '') != '':
        f['продано'] = float(r['продано'])
    if r.get('ответ_через_мин', '') != '':
        f['ответ дольше часа'] = 1.0 if float(r['ответ_через_мин']) > 60 else 0.0
    return f


def train(rows, l2=5.0, epochs=400, lr=0.5, keys=None):
    X = [feats(r) for r in rows]
    y = [int(r['вернулся_за_60_дней']) for r in rows]
    if keys is None:
        keys = sorted({k for x in X for k in x})
    w = {k: 0.0 for k in keys}
    b = 0.0
    n = len(X)
    for _ in range(epochs):
        g = {k: 0.0 for k in keys}
        gb = 0.0
        for x, t in zip(X, y):
            z = b + sum(w[k] * v for k, v in x.items() if k in w)
            p = 1 / (1 + math.exp(-z))
            d = p - t
            gb += d
            for k, v in x.items():
                if k in g:
                    g[k] += d * v
        for k in keys:
            w[k] -= lr * (g[k] + l2 * w[k]) / n
        b -= lr * gb / n
    return w, b


def score(model, r):
    w, b = model
    z = b + sum(w.get(k, 0.0) * v for k, v in feats(r).items())
    return 1 / (1 + math.exp(-z))


LABELS = {'прошлых_заявок>=3': 'три и больше прошлых заявок', 'прошлых_заявок': 'есть прошлые заявки', 'скидка': 'получал скидку',
          'продано': 'заявка закончилась продажей', 'ответ дольше часа': 'ждал ответа дольше часа', 'доставка': 'заказывал доставку'}
PREFIX = {'тип_клиента': 'тип клиента', 'manager': 'менеджер', 'канал': 'канал', 'группа_товара': 'товар'}


def label(k):
    if k in LABELS:
        return LABELS[k]
    if '=' in k:
        a, b = k.split('=', 1)
        return f'{PREFIX.get(a, a)}: {b}'
    return k


def explain(model, r, top=3):
    """Признаки, которые сильнее всего повышают оценку этой заявки."""
    w, _ = model
    c = sorted(((w.get(k, 0.0) * v, k) for k, v in feats(r).items() if v), reverse=True)
    out = []
    for s, k in c:
        if s <= 0.05 or len(out) >= top:
            break
        if k == 'прошлых_заявок' and 'три и больше прошлых заявок' in out:
            continue
        out.append(label(k))
    return out


def pick(model, rows, n=25):
    ranked = sorted(rows, key=lambda r: (-score(model, r), r['app_id']))
    return ranked[:n]


def usable_keys(train_rows, test_rows):
    """Берём только признаки, которые есть и в обучении, и в закрытом наборе."""
    a = {k for r in train_rows for k in feats(r)}
    b = {k for r in test_rows for k in feats(r)}
    return sorted(a & b)


def run(open_path, closed_path, out_path, log=print):
    tr, te = rd(open_path), rd(closed_path)
    model = train(tr, keys=usable_keys(tr, te))
    chosen = pick(model, te)
    with open(out_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['app_id'])
        for r in chosen:
            w.writerow([r['app_id']])
    if log:
        log(f'выбрано {len(chosen)} заявок из {len(te)}; ожидаемая доля вернувшихся {sum(score(model, r) for r in chosen) / len(chosen):.2f}')
    return model, chosen


if __name__ == '__main__':
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    run(*sys.argv[1:4])
