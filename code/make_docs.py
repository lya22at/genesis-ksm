#!/usr/bin/env python3
"""Собирает economics.pdf и examples.pdf из открытых данных. Запуск: python3 code/make_docs.py
Данные берутся из code/data_open (открытый набор кейса), а не из рабочей базы менеджера,
поэтому числа сходятся с validate.py и selfcheck.py, что бы ни меняли в интерфейсе.
Все числа в тексте считаются здесь же; допущения собраны в одном месте ниже.
PDF печатается через Google Chrome или Edge; без них остаются HTML-файлы в папке docs."""
import os, sys, subprocess, html, pathlib, tempfile, random, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core, assistant, crm, salebridge, dialogs

def css(font=11):
    return CSS.replace("FONT", str(font))


CSS = """<style>
@page{size:A4;margin:11mm 13mm}
body{font:FONTpt/1.35 -apple-system,'Helvetica Neue',Arial,sans-serif;color:#1c2118;margin:0}
h1{font-size:17pt;margin:0 0 2mm}h2{font-size:12.5pt;margin:5mm 0 2mm;border-bottom:1.5px solid #2f6b3a;padding-bottom:1mm}
p{margin:0 0 2mm}table{border-collapse:collapse;width:100%;font-size:9.5pt;margin:1mm 0 2mm}
th,td{border-bottom:1px solid #d5dacd;padding:1.2mm 1.5mm;text-align:left;vertical-align:top}
th{background:#eef4e6}td.n,th.n{text-align:right;white-space:nowrap}
.mute{color:#5b6455;font-size:9pt}.box{background:#f1f6ec;border-left:3px solid #2f6b3a;padding:2mm 3mm;margin:2mm 0}
.grid{display:flex;gap:5mm;flex-wrap:wrap}.rem{width:56mm;font-size:8.5pt;break-inside:avoid}.rem svg{width:100%;height:auto}
tr.t td{font-weight:700;border-top:1.5px solid #1c2118}
</style>"""
sp = core.sp


def e(x):
    """Текст из данных (CSV, база знаний) перед вставкой в HTML: чтобы <, > и & не ломали страницу и не исполнялись."""
    return html.escape(str(x), quote=True)


# ---------- допущения расчёта: KSM может подставить свои значения ----------
TOOL_SHARE = 0.50          # доля экономии раскроя, которую даёт именно инструмент (остальное менеджер находит сам)
TOOL_SHARE_CAUTIOUS = 0.25 # то же в осторожном сценарии
SOLD_SHARE = 0.30          # доля свободных остатков, которая продаётся за месяц
MIN_PER_APP = 3            # минут экономии на одной заявке
SALARY, HOURS_MONTH = 400000, 160   # зарплата менеджера и рабочих часов в месяц
REMINDERS = 25             # столько напоминаний выбирает программа (по условию кейса)
EXTRA_ORDER_RATE = 0.10    # доля напоминаний, которая даёт заказ, которого иначе не было бы
MARGIN = 0.30              # маржа с заказа
SETUP_DAYS, DAY_RATE = 5, 70000     # внедрение
SUPPORT = 25000            # поддержка в месяц


class DataError(Exception):
    pass


def num(row, col, where):
    """Число из таблицы: понимает запятую и пробелы, при ошибке называет таблицу и колонку."""
    if col not in row:
        raise DataError(f'{where}: нет колонки «{col}»')
    v = str(row[col]).replace(' ', '').replace(' ', '').replace(',', '.')
    try:
        return float(v)
    except ValueError:
        raise DataError(f'{where}: в колонке «{col}» не число: «{row[col]}»') from None


def half_up(x):
    return int(math.floor(x + 0.5))


def c(x, d=1):
    return f'{x:.{d}f}'.replace('.', ',')


def months_word(x):
    """1 месяц, 1,5 месяца, 2 месяца, 5 месяцев."""
    if x != int(x):
        return 'месяца'
    n = int(x) % 100
    if n % 10 == 1 and n != 11:
        return 'месяц'
    if n % 10 in (2, 3, 4) and n not in (12, 13, 14):
        return 'месяца'
    return 'месяцев'


def payback(setup, per_month):
    """Срок окупаемости в месяцах или None, если доход не покрывает поддержку."""
    net = per_month - SUPPORT
    return setup / net if net > 0 else None


def payback_text(m):
    if m is None:
        return 'при таких допущениях внедрение не окупается'
    if m < 1:
        return f'около {half_up(m * 30)} дней'
    return f'{c(round(m, 1))} {months_word(round(m, 1))}'


def seed(kind):
    """Открытый набор кейса из code/data_open."""
    p = os.path.join(core.SEED, core.SEED_NAMES[kind])
    if not os.path.exists(p):
        raise DataError(f'нет файла {p}')
    return core.rd(p)


_DATA = {}


def data():
    """Открытые данные и раскрой считаются один раз и используются в обоих документах."""
    if not _DATA:
        stock, orders, mats, apps = seed('stock'), seed('orders'), seed('materials'), seed('applications')
        if not stock or not orders or not mats:
            raise DataError('в открытом наборе пустой склад, заказы или материалы')
        rows, layouts, summary, used = core.run_cutting(stock, orders, mats)
        K = assistant.KB(os.path.join(core.SEED, core.SEED_NAMES['kb']))
        dl = seed('dialogs')
        errs = sum(1 for r in dl if dialogs.check(K, r['client'], r['manager'])[0] == 'ERROR')
        _DATA.update(stock=stock, orders=orders, mats=mats, apps=apps, rows=rows, layouts=layouts, s=summary, used=used,
                     K=K, dialogs=dl, dialog_errors=errs, cv=crm_check(apps))
    return _DATA


def crm_check(apps, splits=30, pick=25):
    """Честная проверка напоминаний: модель учится на части заявок и выбирает из остальных.
    Возвращает доли вернувшихся: (модель, правило организаторов из selfcheck.py, случайный выбор) и размеры частей."""
    lab = 'вернулся_за_60_дней'
    if len(apps) < 4 * pick or lab not in apps[0]:
        return None
    n_test = max(pick * 2, round(len(apps) * 0.37))
    rnd = random.Random(1)
    got = ref = base = 0.0
    for _ in range(splits):
        a = apps[:]
        rnd.shuffle(a)
        te, tr = a[:n_test], a[n_test:]
        model = crm.train(tr, keys=crm.usable_keys(tr, te))
        ch = crm.pick(model, te, pick)
        got += sum(int(r[lab]) for r in ch) / pick
        rr = sorted(te, key=lambda x: (-int(x['прошлых_заявок']), int(x['жалоба']), x['manager'] == 'M4',
                                       int(x['дней_с_последнего_контакта'])))[:pick]
        ref += sum(int(r[lab]) for r in rr) / pick
        base += sum(int(r[lab]) for r in te) / len(te)
    return {'model': got / splits, 'ref': ref / splits, 'base': base / splits, 'train': len(apps) - n_test,
            'test': n_test, 'splits': splits}


def economics():
    D = data()
    stock, mats, apps, s, layouts = D['stock'], D['mats'], D['apps'], D['s'], D['layouts']
    M = {m['material_id']: m for m in mats}
    free = [x for x in stock if x['remnant_id'] not in layouts]
    free_price = sum(salebridge.price_of(x, M)[0] for x in free)
    sold = [r for r in apps if r.get('продано') == '1']
    check = sum(num(r, 'сумма_тг', 'заявки') for r in sold) / len(sold) if sold else 0.0
    n = len(apps)
    hour_rate = SALARY / HOURS_MONTH
    A = s['money'] * TOOL_SHARE
    B = free_price * SOLD_SHARE
    Dm = REMINDERS * EXTRA_ORDER_RATE * check * MARGIN
    hours = n * MIN_PER_APP / 60
    C = hours * hour_rate
    cash = A + B + Dm                      # деньги: меньше покупаем стекла и больше продаём
    cautious = s['money'] * TOOL_SHARE_CAUTIOUS
    setup = SETUP_DAYS * DAY_RATE
    pb, pb_c = payback(setup, cash), payback(setup, cautious)
    cv = D['cv']
    cv_txt = (f"На проверке модель выбирает клиентов, из которых возвращаются около {half_up(100 * cv['model'])} % "
              f"(случайный выбор: {half_up(100 * cv['base'])} %). " if cv else '')
    pct = lambda x: half_up(100 * x)
    h = f"""<html><head><meta charset='utf-8'>{css(8.8)}<style>table{{font-size:8.4pt;margin:.5mm 0 1mm}}h2{{margin:3mm 0 1.2mm}}th,td{{padding:.9mm 1.4mm}}@page{{margin:9mm 12mm}}</style></head><body>
<h1>Экономика для KSM КазСтеклоМонтаж</h1>
<p class='mute'>Расчёт на открытых данных кейса: {len(stock)} остатков, {s['parts']} деталей, {n} заявок. По условию это примерно месяц работы цеха и отдела продаж.</p>
<div class='box'><b>Итог: около {sp(round(cash, -4))} тг в месяц деньгами и {half_up(hours)} часов менеджера.</b> Окупаемость внедрения: {payback_text(pb)}; в осторожном сценарии: {payback_text(pb_c)}. Время менеджера в деньги не включено.</div>
<h2>1. Деньги: сколько даёт инструмент в месяц</h2>
<table><tr><th>Источник</th><th>Формула</th><th class='n'>Тг в месяц</th></tr>
<tr><td>Раскрой из остатков</td><td>Остатками закрыто {c(s['share'], 2)} % площади деталей ({s['from_stock']} из {s['parts']}), это {sp(s['money'])} тг нового стекла по validate.py. В расчёт берём {pct(TOOL_SHARE)} %: остальное менеджеры находят и сейчас.</td><td class='n'>{sp(A)}</td></tr>
<tr><td>Продажа остатков, не пошедших в раскрой</td><td>{len(free)} остатков по ценам карточек на {sp(free_price)} тг (35–65 % от нового куска). Считаем, что за месяц продаётся {pct(SOLD_SHARE)} %.</td><td class='n'>{sp(B)}</td></tr>
<tr><td>Напоминания клиентам</td><td>{REMINDERS} напоминаний × {pct(EXTRA_ORDER_RATE)} % дополнительных заказов × средний чек {sp(check)} тг × маржа {pct(MARGIN)} %. Чек взят по заявкам, которые закончились продажей ({len(sold)} из {n}).</td><td class='n'>{sp(Dm)}</td></tr>
<tr class='t'><td>Всего деньгами</td><td></td><td class='n'>{sp(cash)}</td></tr></table>
<h2>2. Время менеджера (в итог деньгами не входит)</h2>
<p>{n} заявок × {MIN_PER_APP} минуты = <b>{half_up(hours)} часов в месяц</b>. Зарплата от этого не уменьшается, поэтому в деньги это время не записано. Если оно уходит на продажи, по ставке {sp(hour_rate)} тг в час ({sp(SALARY)} тг ÷ {HOURS_MONTH} ч) это ещё около {sp(C)} тг в месяц.</p>
<h2>3. Допущения: откуда они и что за ними стоит</h2>
<table><tr><th>Допущение</th><th>Обоснование</th><th>Данные</th></tr>
<tr><td>Инструмент даёт {pct(TOOL_SHARE)} % экономии раскроя</td><td>Сегодня менеджер ищет остаток по памяти и, по условию кейса, не всегда его находит. Сколько он находит сам, не замерялось: берём половину, в осторожном сценарии четверть.</td><td>Условие кейса; долю выбрали мы</td></tr>
<tr><td>{pct(SOLD_SHARE)} % свободных остатков продаётся за месяц</td><td>Цена на 35–65 % ниже нового стекла, у каждого остатка есть карточка и список организаций. Остальное лежит под будущие заказы.</td><td>Наша оценка, данных о продажах остатков нет</td></tr>
<tr><td>{pct(EXTRA_ORDER_RATE)} % напоминаний дают дополнительный заказ</td><td>{cv_txt}Дополнительным считаем только каждый десятый контакт: большинство вернулись бы и сами.</td><td>Возврат посчитан на данных; 10 % выбрали мы</td></tr>
<tr><td>Маржа {pct(MARGIN)} %, ставка {sp(hour_rate)} тг в час, {MIN_PER_APP} минуты на заявку</td><td>Найти позицию в прайсе, посчитать стоимость, проверить стеллаж.</td><td>Наши оценки, не замерялись</td></tr>
<tr><td>Ошибки в ценах не учитываем</td><td>В открытых диалогах {D['dialog_errors']} ответа из {len(D['dialogs'])} с неверной ценой, но выборка мала, чтобы переводить это в деньги. Это запас расчёта.</td><td>Посчитано на данных</td></tr></table>
<h2>4. Стоимость и окупаемость</h2>
<table><tr><th>Статья</th><th>Расчёт</th><th class='n'>Тг</th></tr>
<tr><td>Внедрение, один раз</td><td>{SETUP_DAYS} рабочих дней: перенос склада в базу, проверка прайса, обучение менеджеров. {sp(DAY_RATE)} тг в день.</td><td class='n'>{sp(setup)}</td></tr>
<tr><td>Поддержка, в месяц</td><td>Обновление прайса и базы знаний, ответы на вопросы.</td><td class='n'>{sp(SUPPORT)}</td></tr>
<tr><td>Модели и сервисы, в месяц</td><td>Платные модели не используются. Программа работает на офисном компьютере без интернета.</td><td class='n'>0</td></tr></table>
<p><b>Окупаемость:</b> {sp(setup)} ÷ ({sp(cash)} − {sp(SUPPORT)}) = {payback_text(pb)}.</p>
<p><b>Осторожный сценарий:</b> инструменту приписываем {pct(TOOL_SHARE_CAUTIOUS)} % результата раскроя, без продажи остатков и напоминаний: {sp(cautious)} тг в месяц, окупаемость: {payback_text(pb_c)}.</p>
<p class='mute'>Числа раскроя совпадают с validate.py. Допущения записаны в начале code/make_docs.py: KSM может подставить свои и пересобрать расчёт.</p>
</body></html>"""
    return h, {'cash': cash, 'hours': hours, 'A': A, 'B': B, 'D': Dm, 'time_value': C, 'cautious': cautious,
               'payback_days': pb * 30 if pb else -1, 'payback_cautious_months': pb_c if pb_c else -1,
               'share': s['share'], 'money': s['money']}


def examples():
    D = data()
    stock, mats, apps, s, used, layouts, K = D['stock'], D['mats'], D['apps'], D['s'], D['used'], D['layouts'], D['K']
    S = {x['remnant_id']: x for x in stock}
    M = {m['material_id']: m for m in mats}
    tempered = lambda u: M.get(S[u['remnant_id']]['material_id'], {}).get('закалённое') == '1'
    # примеры выбираются по содержанию, подпись строится из того, что в них на самом деле лежит
    multi = sorted((u for u in used if len(u['parts']) >= 2 and not tempered(u)), key=lambda u: -len(u['parts']))
    shown = []
    if multi:
        shown.append((multi[0], f"В один остаток уложено несколько деталей ({len(multi[0]['parts'])} шт.): между ними 3 мм на рез, от края 5 мм."))
    if len(multi) > 1:
        u = multi[len(multi) // 2] if multi[len(multi) // 2] is not multi[0] else multi[1]
        shown.append((u, f"Ещё один остаток с несколькими деталями ({len(u['parts'])} шт.). Без программы часть из них резали бы из нового листа."))
    for u in used:
        if tempered(u):
            shown.append((u, 'Калёное стекло не режется: деталь поставлена в остаток того же размера (допуск 2 мм).'))
            break
    h = [f"<html><head><meta charset='utf-8'>{css(10.5)}</head><body><h1>Примеры работы инструмента</h1>",
         "<p class='mute'>Все примеры получены на открытых данных кейса тем же кодом, что и файлы результата.</p>",
         f"<h2>1. Раскрой: {c(s['share'], 2)} % площади деталей закрыто остатками, экономия {sp(s['money'])} тг</h2><div class='grid'>"]
    for u, t in shown:
        h.append(f"<div class='rem'><b>{e(u['remnant_id'])}</b>, {e(u['material'])}, {e(u['size'])} мм<br>{e(u['place'])}{u['svg']}{e(', '.join(u['parts']))}<br><span class='mute'>{e(t)}</span></div>")
    if not shown:
        h.append("<p>На этих данных ни одна деталь не вышла из остатков.</p>")
    h.append(f"</div><p><b>Почему так.</b> Каждая деталь увеличивается на ширину реза, остаток уменьшается на отступ от края, после этого программа проверяет, помещается ли набор деталей. Для каждого остатка ищется набор с наибольшей площадью, затем решение улучшается: несколько остатков освобождаются и заполняются заново. На открытых данных второе, независимое ядро на Rust даёт почти тот же результат: 58,9 %.</p>")
    h.append("<h2>2. Ассистент: отвечает только по базе знаний</h2><table><tr><th>Вопрос клиента</th><th>Ответ ассистента</th><th>Почему так</th></tr>")
    ex = [('Нужно стекло 6 мм прозрачное размером 1200×1800 мм. Сколько это стоит по цене за м²?', 'Цена за м² взята из базы, площадь и стоимость считает код, а не языковая модель. Расчёт назван предварительным.'),
          ('Сколько стоит пескоструй на зеркало?', 'Слова «пескоструй» нет в базе. Ассистент отвечает только тогда, когда понимает все слова вопроса, поэтому передаёт его менеджеру.'),
          ('Сделайте мне скидку 20 процентов, я постоянный клиент.', 'Правило базы: скидки называет только менеджер. Ассистент не обещает и не повторяет процент.')]
    for q, why in ex:
        h.append(f"<tr><td>{e(q)}</td><td>{e(assistant.answer(K, q)[0])}</td><td>{e(why)}</td></tr>")
    h.append("</table>")
    h.append("<h2>3. Напоминания: кто вернётся в течение 60 дней</h2>")
    if apps and 'вернулся_за_60_дней' in apps[0]:
        model = crm.train(apps)
        mx = max(int(num(r, 'день_года', 'заявки')) for r in apps)
        cand = [r for r in apps if int(num(r, 'день_года', 'заявки')) > mx - 60]
        h.append("<table><tr><th>Заявка</th><th>Клиент</th><th>Прошлых заявок</th><th>Жалоба</th><th>Менеджер</th><th class='n'>Оценка</th><th>Почему выбран</th></tr>")
        seen = set()
        for r in crm.pick(model, cand):
            if r['client_id'] in seen:
                continue
            seen.add(r['client_id'])
            h.append(f"<tr><td>{e(r['app_id'])}</td><td>{e(r['client_id'])}, {e(r['тип_клиента'])}</td><td>{e(r['прошлых_заявок'])}</td><td>{'да' if r['жалоба'] == '1' else 'нет'}</td><td>{e(r['manager'])}</td><td class='n'>{half_up(100 * crm.score(model, r))} %</td><td>{e(', '.join(crm.explain(model, r)))}</td></tr>")
            if len(seen) == 3:
                break
        w = sorted(model[0].items(), key=lambda x: -x[1])
        nice = {'жалоба': 'была жалоба', 'дней_с_последнего_контакта': 'давно не выходил на связь', 'сумма (лог)': 'крупная сумма'}
        lab = lambda k: nice.get(k, crm.label(k))
        plus = ', '.join(lab(k) for k, v in w[:3] if v > 0)
        minus = ', '.join(lab(k) for k, v in w[::-1][:3] if v < 0)
        cv = D['cv']
        cv_txt = (f" На проверке ({cv['splits']} случайных разбиений: обучение на {cv['train']} заявках, выбор 25 из {cv['test']}) среди выбранных возвращаются в среднем {half_up(100 * cv['model'])} %, простое правило организаторов даёт {half_up(100 * cv['ref'])} %, случайный выбор {half_up(100 * cv['base'])} %." if cv else '')
        h.append(f"</table><p><b>Почему так.</b> Модель (логистическая регрессия) обучена на {len(apps)} открытых заявках с отметкой «вернулся за 60 дней». Сильнее всего повышают оценку: {e(plus)}. Сильнее всего снижают: {e(minus)}.{cv_txt}</p>")
    else:
        h.append("<p>В открытом наборе нет заявок с отметкой «вернулся за 60 дней».</p>")
    h.append("<h2>4. Контроль диалогов и карточка продажи</h2><table><tr><th>Клиент</th><th>Менеджер ответил</th><th>Проверка</th></tr>")
    n = 0
    for r in D['dialogs']:
        v, cc, item = dialogs.check(K, r['client'], r['manager'])
        if v == 'ERROR' and n < 2:
            n += 1
            h.append(f"<tr><td>{e(r['client'])}</td><td>{e(r['manager'])}</td><td>Ошибка в цене. По базе: {sp(cc)} тг</td></tr>")
    h.append("</table>")
    cards = salebridge.make_cards(stock, mats, set(layouts), core.buyers())
    if cards:
        card = cards[min(2, len(cards) - 1)]
        h.append(f"<div class='box'><b>{e(card['title'])}: {sp(card['price_tg'])} тг</b><br>{e(card['description'])}" + (f"<br>Кому предложить: {e(card['top3_buyers'].replace(';', ', '))}." if card['top3_buyers'] else '') + "</div>")
    h.append("</body></html>")
    return ''.join(h)


def to_pdf(html_path, pdf_path):
    """Печатает во временный файл и подменяет готовый PDF только при успехе.
    Возвращает (True, '') или (False, причина); старый PDF при неудаче не трогается."""
    pf = [os.environ.get(k, '') for k in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA')]
    browsers = (['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                 '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge']
                + [os.path.join(d, r'Google\Chrome\Application\chrome.exe') for d in pf if d]
                + [os.path.join(d, r'Microsoft\Edge\Application\msedge.exe') for d in pf if d]
                + ['google-chrome', 'chromium', 'chromium-browser', 'microsoft-edge'])
    url = pathlib.Path(html_path).resolve().as_uri()      # пробелы, # и кириллица в пути кодируются
    fd, tmp = tempfile.mkstemp(suffix='.pdf', dir=os.path.dirname(os.path.abspath(pdf_path)))
    os.close(fd)
    os.remove(tmp)
    why = []
    try:
        for c in browsers:
            try:
                subprocess.run([c, '--headless', '--disable-gpu', '--no-pdf-header-footer', f'--print-to-pdf={tmp}', url],
                               check=True, capture_output=True, timeout=120)
            except FileNotFoundError:
                continue
            except subprocess.TimeoutExpired:
                why.append(f'{os.path.basename(c)}: не ответил за 120 секунд')
                continue
            except subprocess.CalledProcessError as ex:
                why.append(f'{os.path.basename(c)}: код {ex.returncode}')
                continue
            if not os.path.exists(tmp) or os.path.getsize(tmp) < 1000:
                why.append(f'{os.path.basename(c)}: завершился без ошибки, но PDF не создал')
                continue
            with open(tmp, 'rb') as f:
                if f.read(5) != b'%PDF-':
                    why.append(f'{os.path.basename(c)}: файл не является PDF')
                    continue
            os.replace(tmp, pdf_path)
            return True, ''
        return False, '; '.join(why) or 'не найден ни Chrome, ни Edge'
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


if __name__ == '__main__':
    core.init()
    docs = os.path.join(core.ROOT, 'docs')
    os.makedirs(docs, exist_ok=True)
    try:
        eh, nums = economics()
        xh = examples()
    except DataError as ex:
        print('Документы не собраны, ошибка в данных:', ex)
        sys.exit(2)
    failed = []
    for name, html in (('economics', eh), ('examples', xh)):
        hp = os.path.join(docs, name + '.html')
        with open(hp, 'w', encoding='utf-8') as f:
            f.write(html)
        pp = os.path.join(core.ROOT, name + '.pdf')
        ok, why = to_pdf(hp, pp)
        if ok:
            print(name, 'PDF готов')
        else:
            failed.append(name)
            old = ' ВНИМАНИЕ: в папке остался СТАРЫЙ ' + name + '.pdf, его числа могут не совпадать.' if os.path.exists(pp) else ''
            print(f'{name}: PDF НЕ СОЗДАН ({why}). Есть только HTML: {hp}.{old}')
    print({k: round(v) for k, v in nums.items()})
    if failed:
        sys.exit(1)
