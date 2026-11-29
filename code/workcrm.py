#!/usr/bin/env python3
"""Рабочая CRM менеджера: сделки с этапами, журнал звонков, задачи для календаря.

Всё, что менеджер создаёт сам, хранится в файле workdata/crm.json на этом компьютере.
На файлы закрытого прогона модуль не влияет.
"""
import datetime, json, os, re

import core

PATH = os.path.join(core.WORK, 'crm.json')
STAGES = ['Новая', 'В работе', 'Счёт выставлен', 'Продано', 'Отказ']
CALL_RESULTS = ['Дозвонились', 'Не ответил', 'Просил перезвонить']
TASK_KINDS = ['Звонок', 'Встреча', 'Напоминание']
SOURCES = ['WhatsApp', 'Telegram', 'Instagram', 'Сайт', 'Вручную']   # откуда пришла заявка
INBOX_MAX = 500
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def today():
    return datetime.date.today().isoformat()


def load():
    if os.path.exists(PATH):
        try:
            with open(PATH, encoding='utf-8') as f:
                d = json.load(f)
        except (ValueError, OSError):
            d = {}
    else:
        d = {}
    for k in ('deals', 'calls', 'tasks', 'inbox'):
        d.setdefault(k, [])
    d.setdefault('seq', 0)
    return d


def save(d):
    os.makedirs(core.WORK, exist_ok=True)
    tmp = PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def reset():
    if os.path.exists(PATH):
        os.remove(PATH)


def state():
    d = load()
    return {'deals': d['deals'], 'calls': d['calls'], 'tasks': d['tasks'], 'stages': STAGES,
            'call_results': CALL_RESULTS, 'task_kinds': TASK_KINDS, 'today': today()}


def _txt(v, n=200):
    return str(v or '').strip()[:n]


def _money(v):
    try:
        x = float(str(v).replace(' ', '').replace(',', '.'))
    except ValueError:
        raise ValueError('Сумма должна быть числом.')
    if x < 0 or x > 1e10:
        raise ValueError('Сумма должна быть от 0.')
    return round(x)


def _date(v, default=None):
    v = _txt(v) or default or today()
    if not DATE.match(v):
        raise ValueError('Дата должна быть в виде ГГГГ-ММ-ДД.')
    datetime.date.fromisoformat(v)
    return v


def _new_id(d, prefix):
    d['seq'] += 1
    return f'{prefix}{d["seq"]:04d}'


def _make_deal(d, b):
    client = _txt(b.get('client'), 60)
    if not client:
        raise ValueError('Укажите клиента.')
    stage = _txt(b.get('stage')) or STAGES[0]
    if stage not in STAGES:
        raise ValueError('Нет такого этапа.')
    deal = {'id': _new_id(d, 'D'), 'client': client, 'group': _txt(b.get('group'), 60), 'sum': _money(b.get('sum') or 0),
            'manager': _txt(b.get('manager'), 30), 'stage': stage, 'note': _txt(b.get('note')), 'created': today(),
            'source': _txt(b.get('source'), 30)}
    d['deals'].append(deal)
    return deal


def deal_save(b):
    d = load()
    if b.get('id'):
        deal = next((x for x in d['deals'] if x['id'] == b['id']), None)
        if not deal:
            raise ValueError('Сделка не найдена.')
        if 'stage' in b:
            if b['stage'] not in STAGES:
                raise ValueError('Нет такого этапа.')
            deal['stage'] = b['stage']
        if 'sum' in b:
            deal['sum'] = _money(b['sum'])
        for k, n in (('client', 60), ('group', 60), ('manager', 30), ('note', 200)):
            if k in b:
                deal[k] = _txt(b[k], n)
    else:
        deal = _make_deal(d, b)
    save(d)
    return {'deal': deal}


def deal_delete(b):
    d = load()
    d['deals'] = [x for x in d['deals'] if x['id'] != b.get('id')]
    save(d)
    return {'ok': True}


def deals_import(rows):
    """Загрузка сделок списком (из файла CSV, разобранного на странице)."""
    d = load()
    n = 0
    for r in rows[:500]:
        try:
            _make_deal(d, r)
            n += 1
        except ValueError:
            continue
    save(d)
    return {'added': n, 'skipped': len(rows) - n}


def deals_from_reminders():
    """Кладёт на доску 25 клиентов из напоминаний как новые сделки (без повторов)."""
    d = load()
    have = {x.get('source') for x in d['deals']}
    apps = {r['app_id']: r for r in core.load('applications') + core.load('applications_new')}
    n = 0
    for r in core.reminders().get('rows', []):
        if 'rem:' + r['app_id'] in have:
            continue
        a = apps.get(r['app_id'], {})
        _make_deal(d, {'client': r['client_id'] or r['app_id'], 'group': r['group'], 'sum': a.get('сумма_тг', 0),
                       'manager': r['manager'], 'source': 'rem:' + r['app_id'],
                       'note': f'Из напоминаний: закажет снова с вероятностью {r["prob"]} %'})
        n += 1
    save(d)
    return {'added': n}


def call_add(b):
    d = load()
    client = _txt(b.get('client'), 60)
    if not client:
        raise ValueError('Укажите клиента.')
    result = _txt(b.get('result')) or CALL_RESULTS[0]
    if result not in CALL_RESULTS:
        raise ValueError('Нет такого итога звонка.')
    call = {'id': _new_id(d, 'C'), 'client': client, 'date': _date(b.get('date')), 'result': result,
            'note': _txt(b.get('note'), 400), 'manager': _txt(b.get('manager'), 30)}
    d['calls'].append(call)
    save(d)
    return {'call': call}


def task_save(b):
    d = load()
    if b.get('id'):
        t = next((x for x in d['tasks'] if x['id'] == b['id']), None)
        if not t:
            raise ValueError('Задача не найдена.')
        if 'done' in b:
            t['done'] = bool(b['done'])
        if 'date' in b:
            t['date'] = _date(b['date'])
    else:
        kind = _txt(b.get('kind')) or TASK_KINDS[0]
        if kind not in TASK_KINDS:
            raise ValueError('Нет такого вида задачи.')
        text = _txt(b.get('text'))
        client = _txt(b.get('client'), 60)
        if not text and not client:
            raise ValueError('Напишите, что нужно сделать, или укажите клиента.')
        t = {'id': _new_id(d, 'T'), 'date': _date(b.get('date')), 'time': _txt(b.get('time'), 5), 'kind': kind,
             'client': client, 'text': text, 'done': False}
        d['tasks'].append(t)
    save(d)
    return {'task': t}


def task_delete(b):
    d = load()
    d['tasks'] = [x for x in d['tasks'] if x['id'] != b.get('id')]
    save(d)
    return {'ok': True}


def board(manager='', group='', client='', ctype='', days=0):
    """Одна доска: сделки менеджера и заявки из файла вместе.

    Заявка из файла с отметкой «продано» стоит в колонке «Продано», без неё в колонке «Отказ».
    Если менеджер перетащил заявку на другой этап, она становится сделкой и из истории не дублируется.
    Фильтры: менеджер, вид товара, клиент (часть номера или имени), тип клиента, последние days дней.
    У заявок из файла срок считается по колонке «день_года», у своих сделок по дате создания.
    """
    d = load()
    apps = core.load('applications')
    taken = {x.get('source') for x in d['deals']}
    client = client.strip().lower()
    last = max((int(r['день_года']) for r in apps), default=0)
    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat() if days else ''

    def deal_ok(x):
        return ((not manager or x.get('manager') == manager) and (not group or x.get('group') == group)
                and (not client or client in x.get('client', '').lower()) and not ctype
                and (not since or x.get('created', '') >= since))

    def app_ok(r):
        return ((not manager or r['manager'] == manager) and (not group or r['группа_товара'] == group)
                and (not client or client in r.get('client_id', '').lower()) and (not ctype or r['тип_клиента'] == ctype)
                and (not days or int(r['день_года']) > last - days))

    cols = []
    for st in STAGES:
        mine = [x for x in d['deals'] if x['stage'] == st and deal_ok(x)]
        cards = [dict(x, kind='deal') for x in reversed(mine)]
        n, money = len(mine), sum(x['sum'] for x in mine)
        hist = []
        if st in ('Продано', 'Отказ') and apps and 'продано' in apps[0]:
            want = '1' if st == 'Продано' else '0'
            hist = sorted((r for r in apps if r['продано'] == want and r['app_id'] not in taken and app_ok(r)),
                          key=lambda r: -int(r['день_года']))
            n += len(hist)
            money += sum(float(r['сумма_тг']) for r in hist)
            cards += [{'kind': 'app', 'id': 'app:' + r['app_id'], 'client': r.get('client_id', ''), 'type': r['тип_клиента'],
                       'group': r['группа_товара'], 'sum': round(float(r['сумма_тг'])), 'manager': r['manager'],
                       'day': int(r['день_года']), 'back': r.get('вернулся_за_60_дней', ''),
                       'complaint': r.get('жалоба', '')} for r in hist[:30]]
        cols.append({'stage': st, 'n': n, 'money': round(money), 'cards': cards, 'hidden': max(0, len(hist) - 30)})
    groups = sorted({r['группа_товара'] for r in apps} | {x['group'] for x in d['deals'] if x.get('group')})
    return {'cols': cols, 'managers': sorted({r['manager'] for r in apps}), 'mine': len(d['deals']), 'apps': len(apps),
            'groups': groups, 'types': sorted({r['тип_клиента'] for r in apps}),
            'shown': sum(c['n'] for c in cols), 'money': sum(c['money'] for c in cols)}


def reopen(b):
    """Заявку из файла перетащили на другой этап: заводим по ней сделку."""
    app_id = _txt(b.get('app_id'), 30)
    stage = _txt(b.get('stage'))
    if stage not in STAGES:
        raise ValueError('Нет такого этапа.')
    a = next((r for r in core.load('applications') if r['app_id'] == app_id), None)
    if not a:
        raise ValueError('Заявка не найдена.')
    d = load()
    if any(x.get('source') == app_id for x in d['deals']):
        raise ValueError('По этой заявке уже есть сделка.')
    deal = _make_deal(d, {'client': a.get('client_id') or app_id, 'group': a['группа_товара'], 'sum': a['сумма_тг'],
                          'manager': a['manager'], 'stage': stage, 'source': app_id, 'note': f'Из заявки {app_id}'})
    save(d)
    return {'deal': deal}


def _size(v):
    try:
        x = int(float(v or 0))
    except (TypeError, ValueError):
        return 0
    return x if 0 < x <= 10000 else 0


def inbox_add(b):
    """Новая входящая заявка: из мессенджера или введённая менеджером.

    По каждой заявке сразу появляются сделка на этапе «Новая» и задача в календаре на сегодня.
    Одинаковая заявка, введённая вручную в тот же день, второй раз не заводится.
    """
    d = load()
    source = _txt(b.get('source')) or 'Вручную'
    if source not in SOURCES:
        raise ValueError('Нет такого источника заявки.')
    client = _txt(b.get('client'), 60) or 'Клиент без имени'
    text = _txt(b.get('text'), 500)
    material_id, material = _txt(b.get('material_id'), 40), _txt(b.get('material'), 60)
    length, width = _size(b.get('length')), _size(b.get('width'))
    sized = bool(material_id and length and width)
    if not text and not sized:
        raise ValueError('В заявке нет ни текста, ни материала с размерами.')
    if source == 'Вручную':
        same = next((x for x in d['inbox'] if x['source'] == source and x['date'] == today() and x['client'] == client
                     and x['material_id'] == material_id and x['length'] == length and x['width'] == width), None)
        if same:
            return {'item': same, 'repeat': True}
    what = f'{material} {length}×{width} мм' if sized else text[:80]
    item = {'id': _new_id(d, 'Q'), 'date': today(), 'time': datetime.datetime.now().strftime('%H:%M'), 'source': source,
            'client': client, 'text': text, 'material_id': material_id, 'material': material, 'length': length,
            'width': width, 'sum': _money(b.get('sum') or 0), 'status': 'новая'}
    deal = _make_deal(d, {'client': client, 'group': _txt(b.get('group'), 60), 'sum': item['sum'], 'stage': STAGES[0],
                          'source': 'inbox:' + item['id'], 'note': f'Заявка ({source}): {what}'})
    task = {'id': _new_id(d, 'T'), 'date': today(), 'time': item['time'], 'kind': TASK_KINDS[0], 'client': client,
            'text': f'Ответить на заявку ({source}): {what}'[:200], 'done': False, 'source': 'inbox:' + item['id']}
    d['tasks'].append(task)
    item['deal'], item['task'] = deal['id'], task['id']
    d['inbox'] = (d['inbox'] + [item])[-INBOX_MAX:]
    save(d)
    return {'item': item, 'deal': deal, 'task': task}


def inbox_list():
    d = load()
    return {'rows': list(reversed(d['inbox']))[:100], 'new': sum(1 for x in d['inbox'] if x['status'] == 'новая'),
            'sources': SOURCES}


def inbox_done(b):
    """Менеджер разобрал заявку: она остаётся в списке с отметкой «обработана»."""
    d = load()
    item = next((x for x in d['inbox'] if x['id'] == b.get('id')), None)
    if not item:
        raise ValueError('Заявка не найдена.')
    item['status'] = 'обработана'
    save(d)
    return {'item': item}


def inbox_take(item_id):
    """Менеджер взял заявку в работу (из программы или из Telegram): заявка обработана, задача закрыта,
    сделка переходит на этап «В работе»."""
    d = load()
    item = next((x for x in d['inbox'] if x['id'] == item_id), None)
    if not item:
        raise ValueError('Заявка не найдена.')
    item['status'] = 'обработана'
    for t in d['tasks']:
        if t['id'] == item.get('task'):
            t['done'] = True
    for x in d['deals']:
        if x['id'] == item.get('deal') and x['stage'] == STAGES[0]:
            x['stage'] = STAGES[1]
    save(d)
    return item
