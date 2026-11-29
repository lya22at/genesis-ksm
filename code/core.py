#!/usr/bin/env python3
"""Общая логика: рабочие данные, сквозной сценарий, статистика менеджеров, схемы раскроя, полный прогон."""
import csv, os, shutil, io, html

import cutting, assistant, crm, dialogs, salebridge, engine

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SEED = os.path.join(HERE, 'data_open')          # открытые данные кейса, лежат вместе с кодом
WORK = os.path.join(ROOT, 'workdata')           # рабочая база менеджера (меняется из интерфейса)
OUT = os.path.join(ROOT, 'out')                 # результаты
BUYERS = os.path.join(ROOT, 'buyers_top50.csv')

FILES = {
    'stock': 'stock.csv', 'orders': 'orders.csv', 'materials': 'materials.csv', 'kb': 'ksm_knowledge_base.json',
    'questions': 'questions.csv', 'applications': 'applications.csv', 'applications_new': 'applications_new.csv',
    'dialogs': 'dialogs.csv',
}
SEED_NAMES = {
    'stock': 'stock_open.csv', 'orders': 'orders_open.csv', 'materials': 'materials.csv',
    'kb': 'ksm_knowledge_base.json', 'questions': 'questions_open.csv', 'applications': 'applications_open.csv',
    'dialogs': 'dialogs_open.csv',
}
STOCK_COLS = ['remnant_id', 'material_id', 'длина_мм', 'ширина_мм', 'возраст_дней', 'дефект', 'место']


def path(kind):
    return os.path.join(WORK, FILES[kind])


def init():
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    for k, name in SEED_NAMES.items():
        if not os.path.exists(path(k)):
            shutil.copy(os.path.join(SEED, name), path(k))


def reset():
    for k in FILES:
        if os.path.exists(path(k)):
            os.remove(path(k))
    init()


def rd(p):
    with open(p, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def load(kind):
    p = path(kind)
    return rd(p) if os.path.exists(p) else []


def save_stock(rows):
    with open(path('stock'), 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=STOCK_COLS, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def kb():
    return assistant.KB(path('kb'))


def buyers():
    return rd(BUYERS) if os.path.exists(BUYERS) else []


def sp(x):
    return f'{int(round(x)):,}'.replace(',', ' ')


# ---------- схема раскроя ----------

def svg(remnant, lay, width=250):
    """remnant: строка склада; lay: [(part_id, x, y, w, h)] в мм."""
    W, H = int(remnant['длина_мм']), int(remnant['ширина_мм'])
    k = width / W
    h = max(40, H * k)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{h:.0f}" viewBox="0 0 {W} {H}">',
           f'<rect x="0" y="0" width="{W}" height="{H}" fill="#eef4e6" stroke="#4d6b2f" stroke-width="{2 / k:.1f}"/>']
    fs = 12 / k
    for pid, x, y, w, hh in lay:
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{hh}" fill="#9fd356" stroke="#33511c" stroke-width="{1.5 / k:.1f}"/>')
        out.append(f'<text x="{x + w / 2}" y="{y + hh / 2}" font-size="{fs:.0f}" text-anchor="middle" dominant-baseline="middle" '
                   f'font-family="sans-serif" fill="#1d2b10">{html.escape(str(pid))} {w}×{hh}</text>')
    out.append('</svg>')
    return ''.join(out)


# ---------- раскрой всех заказов ----------

def run_cutting(stock, orders, mats, iters=8000, log=None):
    rows, layouts = engine.solve(stock, orders, mats, iters=iters, log=log)
    M = {m['material_id']: m for m in mats}
    S = {s['remnant_id']: s for s in stock}
    P = {o['part_id']: o for o in orders}
    tot = sum(int(o['длина_мм']) * int(o['ширина_мм']) for o in orders)
    cov, money = 0, 0.0
    by_mat = {}
    for r in rows:
        o = P[r['part_id']]
        a = int(o['длина_мм']) * int(o['ширина_мм'])
        d = by_mat.setdefault(o['material_id'], {'parts': 0, 'from_stock': 0, 'area': 0, 'cov': 0, 'money': 0.0})
        d['parts'] += 1
        d['area'] += a
        if r['remnant_id'] != 'NEW':
            price = float(M[o['material_id']]['цена_нового_стекла_тг_за_м2'])
            cov += a
            money += a / 1e6 * price
            d['from_stock'] += 1
            d['cov'] += a
            d['money'] += a / 1e6 * price
    used = []
    for rid, lay in sorted(layouts.items()):
        s = S[rid]
        items = [(p.id, x, y, w, h) for p, x, y, w, h, rot in lay]
        used.append({'remnant_id': rid, 'material': M[s['material_id']]['название'], 'size': f"{s['длина_мм']}×{s['ширина_мм']}",
                     'place': s.get('место', ''), 'parts': [f'{pid} ({w}×{h})' for pid, x, y, w, h in items],
                     'svg': svg(s, items)})
    summary = {'parts': len(orders), 'from_stock': sum(1 for r in rows if r['remnant_id'] != 'NEW'),
               'share': round(100 * cov / tot, 2) if tot else 0, 'money': round(money), 'area_cov': round(cov / 1e6, 2),
               'area_total': round(tot / 1e6, 2), 'remnants_used': len(layouts), 'remnants_total': len(stock),
               'by_material': [{'material': M[k]['название'], **{a: (round(b / 1e6, 2) if a in ('area', 'cov') else round(b)) for a, b in v.items()}}
                               for k, v in sorted(by_mat.items())]}
    return rows, layouts, summary, used


# ---------- сквозной сценарий ----------

GROUP = {'mirror': 'зеркала', 'temp': 'калёное'}


def group_of(material_id):
    for k, v in GROUP.items():
        if material_id.startswith(k):
            return v
    return 'стекло'


def kb_name_for(K, mat):
    """Название позиции базы знаний для материала склада (совпадение по названию, затем по цене за м²)."""
    for x in K.items:
        if x['it']['название'] == mat['название']:
            return x['it']
    price = float(mat['цена_нового_стекла_тг_за_м2'])
    key = assistant.toks(mat['название'])
    for x in K.items:
        if x['it'].get('цена_за_м2_тг') == price and all(t in x['toks'] for t in key):
            return x['it']
    return None


def remind_candidates(group, n=5):
    apps = load('applications')
    if not apps or 'вернулся_за_60_дней' not in apps[0]:
        return []
    model = crm.train(apps)
    last = {}
    for r in apps:
        if r['client_id'] not in last or int(r['день_года']) >= int(last[r['client_id']]['день_года']):
            last[r['client_id']] = r
    c = [r for r in last.values() if r['группа_товара'] == group]
    c.sort(key=lambda r: -crm.score(model, r))
    return [{'client_id': r['client_id'], 'type': r['тип_клиента'], 'manager': r['manager'], 'past': r['прошлых_заявок'],
             'channel': r['канал'], 'prob': round(100 * crm.score(model, r)), 'why': crm.explain(model, r)} for r in c[:n]]


def through(material_id, length, width, premium=False):
    stock, mats = load('stock'), load('materials')
    M = {m['material_id']: m for m in mats}
    if material_id not in M:
        return {'error': 'Нет такого материала'}
    mat = M[material_id]
    l, w = max(length, width), min(length, width)
    area = l * w / 1e6
    cost = area * float(mat['цена_нового_стекла_тг_за_м2'])
    fits = cutting.find_remnants(stock, mats, material_id, l, w, premium)
    res = {'material': mat['название'], 'size': f'{l}×{w}', 'area': round(area, 3), 'cost_new': round(cost), 'options': []}
    for f in fits[:5]:
        s = f['remnant']
        pw, ph = (w, l) if f['rot'] else (l, w)
        tempered = mat.get('закалённое') == '1'
        lay = [('деталь', 0 if tempered else 5, 0 if tempered else 5, int(s['длина_мм']) if tempered else pw, int(s['ширина_мм']) if tempered else ph)]
        res['options'].append({'remnant_id': s['remnant_id'], 'size': f"{s['длина_мм']}×{s['ширина_мм']}", 'place': s.get('место', ''),
                               'age': s.get('возраст_дней', ''), 'defect': s.get('дефект') == '1',
                               'waste_m2': round(f['waste_mm2'] / 1e6, 2), 'rot': f['rot'], 'svg': svg(s, lay, 220)})
    K = kb()
    item = kb_name_for(K, mat)
    if item:
        base, _ = assistant.answer(K, f"{item['название']} размером {l}×{w} мм")
    else:
        base = assistant.TO_MANAGER
    if fits:
        s = fits[0]['remnant']
        res['verdict'] = (f"Подходящий остаток есть: {s['remnant_id']} ({s['длина_мм']}×{s['ширина_мм']} мм), {s.get('место', '')}. "
                          f"Новый лист резать не нужно, экономия {sp(cost)} тг.")
        res['saving'] = round(cost)
    else:
        why = 'Калёное стекло не режется: нужен остаток того же размера (±2 мм), такого нет.' if mat.get('закалённое') == '1' \
            else 'Подходящего остатка нет.'
        res['verdict'] = why + ' Деталь режется из нового листа 3210×2250 мм.'
        res['saving'] = 0
    res['reply'] = base
    if fits:
        s = fits[0]['remnant']
        rp, rnew, _ = salebridge.price_of(s, M)
        res['offer'] = {'remnant_id': s['remnant_id'], 'price': rp, 'new': round(rnew), 'pct': round(100 * rp / rnew)}
        res['message'] = (f"Здравствуйте! Это KSM КазСтеклоМонтаж. У нас есть {mat['название'].lower()} из остатков, "
                          f"кусок {s['длина_мм']}×{s['ширина_мм']} мм. Отдаём за {sp(rp)} тг, из нового листа такой кусок стоит {sp(rnew)} тг. "
                          f"Если актуально, напишите: менеджер подтвердит цену и наличие.")
    else:
        res['message'] = (f"Здравствуйте! Это KSM КазСтеклоМонтаж. Вы уже заказывали у нас {group_of(material_id)}. "
                          f"Если нужно ещё, напишите размеры: менеджер посчитает стоимость.")
    res['remind'] = remind_candidates(group_of(material_id))
    res['group'] = group_of(material_id)
    return res


# ---------- экран «проверка менеджеров» ----------

def manager_stats():
    apps = load('applications')
    out = []
    for m in sorted({r['manager'] for r in apps}):
        a = [r for r in apps if r['manager'] == m]
        n = len(a)
        f = lambda col: sum(float(r[col]) for r in a if r.get(col, '') != '')
        sold = [r for r in a if r.get('продано') == '1']
        out.append({'manager': m, 'n': n,
                    'resp': round(f('ответ_через_мин') / n, 1) if 'ответ_через_мин' in a[0] else None,
                    'conv': round(100 * len(sold) / n, 1) if 'продано' in a[0] else None,
                    'ret': round(100 * f('вернулся_за_60_дней') / n, 1) if 'вернулся_за_60_дней' in a[0] else None,
                    'repeat': round(100 * sum(1 for r in a if int(r['прошлых_заявок']) > 0) / n, 1),
                    'check': round(f('сумма_тг') / n),
                    'check_sold': round(sum(float(r['сумма_тг']) for r in sold) / len(sold)) if sold else None,
                    'compl': round(100 * f('жалоба') / n, 1), 'disc': round(100 * f('скидка') / n, 1)})
    return out


# ---------- напоминания ----------

def reminders():
    tr = load('applications')
    new = load('applications_new')
    if not tr:
        return {'rows': [], 'note': 'Нет файла заявок.'}
    if new:
        cand, note = new, f'Выбрано из загруженного файла новых заявок ({len(new)} шт.).'
    else:
        mx = max(int(r['день_года']) for r in tr)
        cand = [r for r in tr if int(r['день_года']) > mx - 60]
        note = f'Файл новых заявок не загружен: показаны заявки за последние 60 дней из истории ({len(cand)} шт.).'
    model = crm.train(tr, keys=crm.usable_keys(tr, cand))
    chosen = crm.pick(model, cand)
    rows = [{'app_id': r['app_id'], 'client_id': r.get('client_id', ''), 'type': r['тип_клиента'], 'manager': r['manager'],
             'group': r['группа_товара'], 'past': r['прошлых_заявок'], 'days': r['дней_с_последнего_контакта'],
             'prob': round(100 * crm.score(model, r)), 'why': crm.explain(model, r)} for r in chosen]
    w = sorted(model[0].items(), key=lambda x: -abs(x[1]))[:8]
    return {'rows': rows, 'note': note, 'weights': [{'k': crm.label(k), 'w': round(v, 2)} for k, v in w]}


# ---------- полный прогон (закрытые данные) ----------

def find_file(folder, prefix):
    c = sorted(f for f in os.listdir(folder) if f.lower().startswith(prefix) and f.lower().endswith('.csv') and 'key' not in f.lower())
    return os.path.join(folder, c[0]) if c else None


def run_all(src, dst, log=print, iters=8000):
    """src: папка с файлами набора (stock*, orders*, questions*, applications*, dialogs*). dst: куда писать 5 файлов."""
    os.makedirs(dst, exist_ok=True)
    mats_p = find_file(src, 'materials') or path('materials')
    kb_p = os.path.join(src, 'ksm_knowledge_base.json')
    if not os.path.exists(kb_p):
        kb_p = path('kb')
    done = []

    def step(name, files, fn):
        """Один раздел прогона. Ошибка в нём не останавливает остальные разделы."""
        try:
            fn()
            done.extend(files)
        except Exception as e:
            log(f'{name}: ОШИБКА, раздел не посчитан: {type(e).__name__}: {e}')
            for f in files:
                p = os.path.join(dst, f)
                if os.path.exists(p):
                    os.remove(p)

    # сначала быстрые разделы: их файлы готовы за секунды, до долгого раскроя
    q_p = find_file(src, 'questions')
    if q_p:
        step('ассистент', ['answers.csv'],
             lambda: log(f"ассистент: ответов {assistant.run(kb_p, q_p, os.path.join(dst, 'answers.csv'))}"))
    a_p = find_file(src, 'applications')
    if a_p:
        step('напоминания', ['picks.csv'],
             lambda: crm.run(os.path.join(SEED, 'applications_open.csv'), a_p, os.path.join(dst, 'picks.csv'),
                             log=lambda s: log('напоминания: ' + s)))
    d_p = find_file(src, 'dialogs')
    if d_p:
        step('диалоги', ['verdicts.csv'],
             lambda: dialogs.run(kb_p, d_p, os.path.join(dst, 'verdicts.csv'), log=lambda s: log('диалоги: ' + s)))
    st_p, or_p = find_file(src, 'stock'), find_file(src, 'orders')
    if st_p and or_p:
        box = {}

        def cut():
            box['stock'], orders, box['mats'] = rd(st_p), rd(or_p), rd(mats_p)
            rows, box['layouts'], summary, _ = run_cutting(box['stock'], orders, box['mats'], iters, log=log)
            cutting.write_solution(rows, os.path.join(dst, 'solution.csv'))
            log(f"раскрой: {summary['from_stock']} из {summary['parts']} деталей из остатков, доля {summary['share']} %, экономия {sp(summary['money'])} тг")

        def cards():
            c = salebridge.make_cards(box['stock'], box['mats'], set(box['layouts']), buyers())
            salebridge.write_cards(c, os.path.join(dst, 'sale_cards.csv'))
            log(f'карточки продажи: {len(c)}')

        step('раскрой', ['solution.csv'], cut)
        if 'layouts' in box:
            step('карточки продажи', ['sale_cards.csv'], cards)
    else:
        log('раскрой: нет файлов stock*/orders*, пропущено')
    return done


def manager_notes(rows):
    """Короткие выводы для руководителя: кто выделяется в худшую и лучшую сторону."""
    if len(rows) < 2:
        return []
    out = []
    c = lambda x: str(x).replace('.', ',')

    def worst(key, hi, text):
        v = [r for r in rows if r.get(key) is not None]
        if len(v) < 2:
            return
        r = max(v, key=lambda r: r[key]) if hi else min(v, key=lambda r: r[key])
        avg = sum(x[key] for x in v) / len(v)
        if avg and abs(r[key] - avg) / avg >= 0.15:
            out.append({'manager': r['manager'], 'kind': 'bad', 'text': text.format(m=r['manager'], v=c(r[key]), a=c(round(avg, 1)))})

    worst('resp', True, '{m} отвечает клиенту дольше всех: {v} мин при среднем {a} мин.')
    worst('conv', False, '{m}: самая низкая конверсия в продажу, {v} % при средней {a} %.')
    worst('ret', False, 'К {m} клиенты возвращаются реже всего: {v} % при среднем {a} %.')
    worst('compl', True, 'У {m} больше всего жалоб: {v} % заявок при среднем {a} %.')
    worst('disc', True, '{m} чаще всех даёт скидку: {v} % заявок при среднем {a} %.')
    v = [r for r in rows if r.get('conv') is not None]
    if v:
        b = max(v, key=lambda r: r['conv'])
        out.append({'manager': b['manager'], 'kind': 'good', 'text': f"{b['manager']}: лучшая конверсия в продажу, {c(b['conv'])} %."})
    v = [r for r in rows if r.get('resp') is not None]
    if v:
        b = min(v, key=lambda r: r['resp'])
        out.append({'manager': b['manager'], 'kind': 'good', 'text': f"{b['manager']} отвечает быстрее всех: {c(b['resp'])} мин."})
    return out


def stock_value():
    stock, M = load('stock'), {m['material_id']: m for m in load('materials')}
    return round(sum(int(s['длина_мм']) * int(s['ширина_мм']) / 1e6 * float(M[s['material_id']]['цена_нового_стекла_тг_за_м2'])
                     for s in stock if s['material_id'] in M))
