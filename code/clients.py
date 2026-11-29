#!/usr/bin/env python3
"""Клиенты: воронка заявок, карточка клиента с историей и ценность клиента на 60 дней.

Два подхода взяты из открытых проектов, сам код написан заново и не требует установки библиотек:
- воронка «заявка → продажа → повторный заказ» и карточка клиента с историей: как в открытой CRM Krayin;
- ценность клиента = вероятность заказа × ожидаемый чек, где чек клиента с малой историей
  подтягивается к среднему по компании: упрощённый подход моделей ценности клиента из PyMC-Marketing.

Только показ на экране: на файлы закрытого прогона этот модуль не влияет.
"""
import crm

HORIZON = 60      # дней, как в задании
K = 3             # сколько «средних» продаж добавляем клиенту с малой историей


def _sold(r):
    return r.get('продано', '') == '1'


def funnel(apps):
    """Воронка по всем заявкам и по каналам."""
    def line(name, a):
        n = len(a)
        s = sum(1 for r in a if _sold(r))
        b = sum(1 for r in a if r.get('вернулся_за_60_дней') == '1')
        return {'name': name, 'n': n, 'sold': s, 'back': b,
                'sold_pct': round(100 * s / n) if n else 0, 'back_pct': round(100 * b / n) if n else 0,
                'money': round(sum(float(r['сумма_тг']) for r in a if _sold(r)))}
    rows = [line('Все заявки', apps)]
    for ch in sorted({r['канал'] for r in apps}):
        rows.append(line(ch, [r for r in apps if r['канал'] == ch]))
    return rows


def _segment(n, idle, complaint):
    if complaint:
        return 'после жалобы'
    if idle > HORIZON:
        return 'спящий'
    if n >= 3:
        return 'постоянный'
    if n == 1:
        return 'новый'
    return 'активный'


ACTION = {
    'после жалобы': 'Позвонить лично и закрыть жалобу, только потом предлагать новое.',
    'спящий': 'Напомнить о себе: давно не обращался. Предложить подходящий остаток со скидкой.',
    'постоянный': 'Держать в курсе: сообщать о новых остатках его материала.',
    'новый': 'Спросить, всё ли устроило в первом заказе, и предложить следующий.',
    'активный': 'Напомнить через две недели после последней заявки.',
}


def build(apps):
    """Список клиентов с ценностью на 60 дней, по убыванию."""
    if not apps or 'client_id' not in apps[0]:
        return {'rows': [], 'funnel': [], 'note': 'В файле заявок нет номера клиента.'}
    have_sold = 'продано' in apps[0]
    model = crm.train(apps) if 'вернулся_за_60_дней' in apps[0] else None
    last_day = max(int(r['день_года']) for r in apps)
    sold_all = [float(r['сумма_тг']) for r in apps if _sold(r)] if have_sold else [float(r['сумма_тг']) for r in apps]
    mean_check = sum(sold_all) / len(sold_all) if sold_all else 0.0
    conv_all = (len(sold_all) / len(apps)) if have_sold else 1.0

    by = {}
    for r in apps:
        by.setdefault(r['client_id'], []).append(r)
    rows = []
    for cid, a in by.items():
        a.sort(key=lambda r: int(r['день_года']))
        last = a[-1]
        n = len(a)
        sold = [float(r['сумма_тг']) for r in a if _sold(r)] if have_sold else [float(r['сумма_тг']) for r in a]
        # чек и конверсия клиента подтягиваются к средним по компании, пока истории мало
        check = (K * mean_check + sum(sold)) / (K + len(sold))
        conv = (K * conv_all + len(sold)) / (K + n)
        prob = crm.score(model, last) if model else 0.0
        idle = last_day - int(last['день_года'])
        groups = {}
        for r in a:
            groups[r['группа_товара']] = groups.get(r['группа_товара'], 0) + 1
        seg = _segment(n, idle, last.get('жалоба') == '1')
        rows.append({'client_id': cid, 'type': last['тип_клиента'], 'manager': last['manager'], 'n': n,
                     'sold_n': len(sold), 'sold_sum': round(sum(sold)), 'check': round(check),
                     'idle': idle, 'group': max(groups, key=lambda g: (groups[g], g)),
                     'prob': round(100 * prob), 'value': round(prob * conv * check), 'segment': seg})
    rows.sort(key=lambda x: (-x['value'], x['client_id']))
    top = rows[:25]
    money = f'{sum(x["value"] for x in top):,}'.replace(',', ' ')
    note = f'Клиентов: {len(rows)}. Если напомнить 25 самым ценным, ожидаемая выручка за {HORIZON} дней: {money} тг.'
    return {'rows': rows, 'funnel': funnel(apps), 'note': note,
            'total': sum(x['value'] for x in rows), 'top25': sum(x['value'] for x in top)}


def card(apps, cid):
    """Карточка одного клиента: история заявок и что делать дальше."""
    a = sorted((r for r in apps if r.get('client_id') == cid), key=lambda r: int(r['день_года']))
    if not a:
        return {'error': 'Клиент не найден.'}
    me = next((x for x in build(apps)['rows'] if x['client_id'] == cid), None)
    hist = [{'app_id': r['app_id'], 'day': int(r['день_года']), 'group': r['группа_товара'], 'sum': round(float(r['сумма_тг'])),
             'manager': r['manager'], 'channel': r['канал'], 'sold': r.get('продано', ''),
             'complaint': r.get('жалоба', ''), 'discount': r.get('скидка', '')} for r in reversed(a)]
    return {'client': me, 'history': hist, 'action': ACTION[me['segment']]}


STAGES = [('lost', 'Не продано, клиент ушёл', '0', '0'), ('lost_back', 'Не продано, но клиент вернулся', '0', '1'),
          ('won', 'Продано, ждём повторный заказ', '1', '0'), ('won_back', 'Продано, клиент вернулся', '1', '1')]


def deals(apps, manager=''):
    """Доска сделок: заявки по итогу. Колонки строятся из отметок «продано» и «вернулся» в файле заявок."""
    if not apps or 'продано' not in apps[0] or 'вернулся_за_60_дней' not in apps[0]:
        return {'cols': [], 'managers': [], 'note': 'В файле заявок нет отметок «продано» и «вернулся».'}
    managers = sorted({r['manager'] for r in apps})
    a = [r for r in apps if not manager or r['manager'] == manager]
    cols = []
    for key, name, sold, back in STAGES:
        rows = sorted((r for r in a if r['продано'] == sold and r['вернулся_за_60_дней'] == back),
                      key=lambda r: -int(r['день_года']))
        cols.append({'key': key, 'name': name, 'n': len(rows), 'money': round(sum(float(r['сумма_тг']) for r in rows)),
                     'cards': [{'app_id': r['app_id'], 'client_id': r.get('client_id', ''), 'type': r['тип_клиента'],
                                'group': r['группа_товара'], 'sum': round(float(r['сумма_тг'])), 'manager': r['manager'],
                                'day': int(r['день_года']), 'complaint': r.get('жалоба', '')} for r in rows[:30]]})
    return {'cols': cols, 'managers': managers, 'total': len(a)}
