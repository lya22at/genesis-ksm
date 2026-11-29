#!/usr/bin/env python3
"""Страница менеджера KSM. Запуск: python3 code/app.py  ->  http://localhost:8765
Только стандартная библиотека Python 3, интернет не нужен."""
import hmac, json, os, secrets, sys, csv, io, re, threading, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core, assistant, dialogs, salebridge, cutting, clients, workcrm, channels, reports, orders, typos

PORT = int(os.environ.get('PORT', '8765'))
LOCK = threading.Lock()
UPLOAD_HEAD = {  # обязательные колонки при загрузке файла
    'stock': ['remnant_id', 'material_id', 'длина_мм', 'ширина_мм'],
    'orders': ['part_id', 'material_id', 'длина_мм', 'ширина_мм'],
    'materials': ['material_id', 'цена_нового_стекла_тг_за_м2'],
    'questions': ['id', 'question'],
    'applications': ['app_id', 'manager', 'вернулся_за_60_дней'],
    'applications_new': ['app_id', 'manager'],
    'dialogs': ['id', 'client', 'manager'],
}
DOWNLOADS = ['solution.csv', 'sale_cards.csv', 'answers.csv', 'picks.csv', 'verdicts.csv']
# Защита: программа отвечает только своей странице на этом компьютере.
HOSTS = {f'{h}:{PORT}' for h in ('localhost', '127.0.0.1', '[::1]')}
ORIGINS = {f'http://{h}' for h in HOSTS}
MAX_BODY = 20_000_000
# Действия, которые меняют данные: только запросом POST со своей страницы.
WRITES = {'/api/crm/deal', '/api/crm/deal/delete', '/api/crm/import', '/api/crm/reopen', '/api/crm/seed', '/api/crm/call',
          '/api/crm/task', '/api/crm/task/delete', '/api/stock/add', '/api/stock/remove', '/api/closed', '/api/reset',
          '/api/inbox/add', '/api/inbox/done', '/api/inbox/hook', '/api/channels/save'}
HEADERS = {'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer',
           'Cross-Origin-Resource-Policy': 'same-origin'}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def api_state(_):
    mats = core.load('materials')
    return {'materials': [{'id': m['material_id'], 'name': m['название'], 'price': m['цена_нового_стекла_тг_за_м2'],
                           'tempered': m.get('закалённое') == '1'} for m in mats],
            'counts': {k: len(core.load(k)) for k in ('stock', 'orders', 'materials', 'applications', 'applications_new', 'dialogs', 'questions')},
            'buyers': len(core.buyers())}


def api_query(b):
    try:
        l, w = int(float(b.get('length', 0))), int(float(b.get('width', 0)))
    except ValueError:
        return {'error': 'Размеры нужно ввести числами в миллиметрах.'}
    if l <= 0 or w <= 0:
        return {'error': 'Введите длину и ширину детали в миллиметрах.'}
    return core.through(b.get('material_id', ''), l, w, bool(b.get('premium')))


CUT = {'key': None, 'data': None, 'busy': False}
CUT_LOCK = threading.Lock()


def cut_key():
    return tuple(os.path.getmtime(core.path(k)) if os.path.exists(core.path(k)) else 0 for k in ('stock', 'orders', 'materials'))


def compute_cut():
    """Раскрой считается один раз и хранится, пока не изменится склад или заказы."""
    with CUT_LOCK:
        key = cut_key()
        if CUT['key'] == key:
            return CUT['data']
        CUT['busy'] = True
        try:
            stock, orders, mats = core.load('stock'), core.load('orders'), core.load('materials')
            if not stock or not orders:
                CUT['key'], CUT['data'] = key, None
                return None
            rows, layouts, summary, used = core.run_cutting(stock, orders, mats)
            cutting.write_solution(rows, os.path.join(core.OUT, 'solution.csv'))
            cards = salebridge.make_cards(stock, mats, set(layouts), core.buyers())
            salebridge.write_cards(cards, os.path.join(core.OUT, 'sale_cards.csv'))
            M = {m['material_id']: m for m in mats}
            P = {o['part_id']: o for o in orders}
            S = {x['remnant_id']: x for x in stock}
            name = lambda mid: M[mid]['название'] if mid in M else mid
            table = [{'part_id': r['part_id'], 'order': P[r['part_id']].get('order_id', ''), 'material': name(P[r['part_id']]['material_id']),
                      'size': f"{P[r['part_id']]['длина_мм']}×{P[r['part_id']]['ширина_мм']}", 'remnant_id': r['remnant_id'],
                      'place': S[r['remnant_id']].get('место', '') if r['remnant_id'] in S else 'резать из нового листа'} for r in rows]
            free = [x for x in stock if x['remnant_id'] not in layouts and x['material_id'] in M]
            data = {'summary': summary, 'used': used, 'table': table, 'used_ids': set(layouts), 'cards': cards,
                    'free': {'n': len(free), 'price': sum(salebridge.price_of(x, M)[0] for x in free)}}
            CUT['key'], CUT['data'] = key, data
            return data
        finally:
            CUT['busy'] = False


def cut_async():
    if CUT['key'] != cut_key() and not CUT['busy']:
        threading.Thread(target=compute_cut, daemon=True).start()


def api_cut(_):
    d = compute_cut()
    if not d:
        return {'error': 'Загрузите файлы склада и заказов на вкладке «Файлы».'}
    return {'summary': d['summary'], 'used': d['used'], 'table': d['table']}


def api_home(_):
    fresh = CUT['key'] == cut_key()
    d = CUT['data'] if fresh else None
    if not fresh:
        cut_async()
    K = core.kb()
    errs = sum(1 for r in core.load('dialogs') if dialogs.check(K, r['client'], r['manager'])[0] == 'ERROR')
    rows = core.manager_stats()
    notes = [n for n in core.manager_notes(rows) if n['kind'] == 'bad']
    return {'ready': fresh, 'cut': d['summary'] if d else None, 'free': d['free'] if d else None,
            'stock': {'n': len(core.load('stock')), 'value': core.stock_value()},
            'apps': len(core.load('applications')), 'dialogs': {'n': len(core.load('dialogs')), 'errors': errs},
            'note': notes[0]['text'] if notes else '', 'buyers': len(core.buyers())}


def api_stock(_):
    """Остатки склада. Если раскрой уже посчитан, у каждого остатка есть отметка, пошёл ли он в заказы."""
    d = CUT['data'] if CUT['key'] == cut_key() else None
    rows = core.load('stock')
    if d:
        rows = [dict(r, used=r['remnant_id'] in d['used_ids']) for r in rows]
    return {'rows': rows, 'cut_ready': bool(d)}


def api_stock_add(b):
    rows = core.load('stock')
    mats = {m['material_id'] for m in core.load('materials')}
    try:
        l, w = int(float(b['length'])), int(float(b['width']))
    except (KeyError, ValueError):
        return {'error': 'Размеры нужно ввести числами в миллиметрах.'}
    if b.get('material_id') not in mats or l <= 0 or w <= 0:
        return {'error': 'Выберите материал и введите размеры.'}
    n = max([int(re.sub(r'\D', '', r['remnant_id']) or 0) for r in rows] + [0]) + 1
    row = {'remnant_id': f'R{n:03d}', 'material_id': b['material_id'], 'длина_мм': max(l, w), 'ширина_мм': min(l, w),
           'возраст_дней': 0, 'дефект': '1' if b.get('defect') else '0',
           # знаки = + - @ в начале убираем: в Excel такая ячейка стала бы формулой
           'место': str(b.get('place') or '').strip().lstrip('=+-@\t\r ')[:60]}
    rows.append(row)
    core.save_stock(rows)
    return {'ok': True, 'row': row}


def api_stock_remove(b):
    rows = core.load('stock')
    keep = [r for r in rows if r['remnant_id'] != b.get('remnant_id')]
    if len(keep) == len(rows):
        return {'error': 'Такого остатка нет.'}
    core.save_stock(keep)
    return {'ok': True}


def api_ask(b):
    q = str(b.get('q', ''))[:500]
    about_order = orders.answer(q)      # вопрос про заказ из образцов: считаем по правилам расчёта заказа
    if about_order:
        return {'answer': about_order, 'kind': 'compute'}
    kb = core.kb()
    txt, kind = assistant.answer(kb, q)
    if kind == 'manager' and txt == assistant.TO_MANAGER:     # товар не узнан: возможно, в названии опечатка
        fix = typos.suggest(kb, q)
        if fix:
            txt2, kind2 = assistant.answer(kb, fix[0])
            if kind2 in ('price', 'compute', 'hardware'):
                how = ', '.join(f'«{a}» читаю как «{b}»' for a, b in fix[1])
                return {'answer': f'Похоже, в названии опечатка: {how}. {txt2}', 'kind': kind2, 'fixed': True}
    return {'answer': txt, 'kind': kind}


def api_questions(_):
    K = core.kb()
    return {'rows': [{'id': r['id'], 'q': r['question'], 'a': assistant.answer(K, r['question'])[0]} for r in core.load('questions')]}


def api_dialogs(_):
    K = core.kb()
    out = []
    for r in core.load('dialogs'):
        v, c, item = dialogs.check(K, r['client'], r['manager'])
        out.append({'id': r['id'], 'client': r['client'], 'manager': r['manager'], 'verdict': v, 'correct': c, 'item': item})
    return {'rows': out}


def api_cards(_):
    d = compute_cut()
    if not d:
        return {'cards': [], 'note': 'Загрузите файлы склада и заказов на вкладке «Файлы».'}
    B = {b['name']: b for b in core.buyers()}
    cards = [dict(c) for c in d['cards']]
    for c in cards:
        c['buyers'] = [{'name': n, 'url': B.get(n, {}).get('url', ''), 'why': B.get(n, {}).get('why', '')} for n in c['top3_buyers'].split(';') if n]
    return {'cards': cards, 'buyers': core.buyers(), 'free': d['free']}


def api_closed(_):
    src = os.path.join(core.ROOT, 'closed_in')
    dst = os.path.join(core.ROOT, 'closed_run')
    if not os.path.isdir(src) or not os.listdir(src):
        return {'error': 'Положите файлы закрытого набора в папку closed_in или загрузите их кнопками выше.'}
    log = []
    done = core.run_all(src, dst, log=log.append)
    return {'log': log, 'files': done, 'dir': dst}


def api_reports(b):
    """Отчёты: продажи за период и склад по видам стекла."""
    try:
        days = max(0, min(366, int(b.get('days') or 0)))
    except (TypeError, ValueError):
        days = 0
    d = CUT['data'] if CUT['key'] == cut_key() else None
    return {'sales': reports.sales(core.load('applications'), days, str(b.get('manager') or '')),
            'stock': reports.stock(core.load('stock'), core.load('materials'), d['used_ids'] if d else None)}


def api_reset(_):
    core.reset()
    workcrm.reset()
    return {'ok': True}


SIZE = re.compile(r'(\d{2,4})\s*(?:[xх×*]|на)\s*(\d{2,4})')


def parse_request(text):
    """Материал и размер из текста сообщения клиента. Чего в тексте нет, то остаётся пустым."""
    low = text.lower().replace('ё', 'е')
    m = SIZE.search(low)
    length, width = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    best, score = None, 0
    for mat in core.load('materials'):
        name = mat['название'].lower().replace('ё', 'е')
        words = sum(1 for t in re.findall(r'[а-яa-z]+', name) if len(t) > 3 and t[:5] in low)
        thick = re.search(r'(\d+)\s*мм', name)
        bonus = 1 if thick and re.search(r'(?<!\d)' + thick.group(1) + r'\s*мм', low) else 0
        if words and words * 2 + bonus > score:
            best, score = mat, words * 2 + bonus
    return best, length, width


def group_of(name):
    low = name.lower().replace('ё', 'е')
    return 'зеркала' if 'зеркал' in low else 'калёное' if 'кален' in low else 'стекло'


def api_inbox_add(b):
    """Входящая заявка: распознаём материал и размер, считаем сумму по прайсу, заводим сделку и задачу."""
    mats = {m['material_id']: m for m in core.load('materials')}
    mat = mats.get(str(b.get('material_id') or ''))
    length, width = b.get('length'), b.get('width')
    if not mat and b.get('text'):
        mat, length, width = parse_request(str(b['text'])[:500])
    row = {'source': b.get('source'), 'client': b.get('client'), 'text': b.get('text'), 'length': length, 'width': width}
    if mat:
        row.update(material_id=mat['material_id'], material=mat['название'], group=group_of(mat['название']))
        l, w = workcrm._size(length), workcrm._size(width)
        row['sum'] = round(l * w / 1e6 * float(mat['цена_нового_стекла_тг_за_м2']))
    return workcrm.inbox_add(row)


def incoming(source, client, text, reply):
    """Сообщение клиента из мессенджера: заводим заявку и, если включено, отвечаем по прайсу."""
    with LOCK:
        item = api_inbox_add({'source': source, 'client': client, 'text': text})['item']
        answer = assistant.answer(core.kb(), text[:500])[0] if channels.load()['auto_reply'] else None
    if answer:
        reply(answer)
    what = f"{item['material']} {item['length']}×{item['width']} мм, {core.sp(item['sum'])} тг" if item['material_id'] and item['length'] else item['text'][:120]
    threading.Thread(target=channels.notify_managers, daemon=True,
                     args=(f"Новая заявка {item['id']} ({source}) от {client}: {what}. Чтобы взять её, напишите: взял {item['id']}",)).start()


def manager_command(text):
    """Ответ боту для менеджеров: остаток по размеру, новые заявки, задачи на сегодня."""
    low = text.lower()
    with LOCK:
        take = re.search(r'(?:взял|беру|в работу)\s+(q\d{1,6})', low)
        if take:
            try:
                x = workcrm.inbox_take(take.group(1).upper())
            except ValueError as e:
                return str(e)
            return f"Заявка {x['id']} ({x['client']}) за вами: сделка переведена на этап «В работе», задача закрыта."
        if 'задач' in low:
            d = workcrm.load()
            rows = [t for t in d['tasks'] if not t.get('done') and t['date'] <= workcrm.today()][-10:]
            return 'Задачи на сегодня:\n' + '\n'.join(f"• {t['client']}: {t['text']}" for t in rows) if rows else 'На сегодня задач нет.'
        if 'заявк' in low:
            rows = [x for x in workcrm.load()['inbox'] if x['status'] == 'новая'][-10:]
            if not rows:
                return 'Новых заявок нет.'
            return 'Новые заявки:\n' + '\n'.join(
                f"• {x['id']}, {x['source']}, {x['client']}: " + (f"{x['material']} {x['length']}×{x['width']} мм, {core.sp(x['sum'])} тг" if x['material_id'] and x['length'] else x['text'][:80])
                for x in rows) + '\nЧтобы взять заявку, напишите: взял и её номер, например «взял ' + rows[-1]['id'] + '».'
        mat, length, width = parse_request(text[:500])
        if mat and length and width:
            r = core.through(mat['material_id'], length, width)
            if 'error' not in r:
                return f"{r['material']} {r['size']} мм\n{r['verdict']}\nСтоимость детали по прайсу: {core.sp(r['cost_new'])} тг.\n\nОтвет клиенту: {r['reply']}"
        answer, kind = assistant.answer(core.kb(), text[:500])
        return None if kind == 'manager' else answer


def hook_key():
    """Ключ для чат-ботов: лежит в файле workdata/hook_key.txt, создаётся при первом обращении."""
    p = os.path.join(core.WORK, 'hook_key.txt')
    if not os.path.exists(p):
        os.makedirs(core.WORK, exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(secrets.token_urlsafe(24))
        os.chmod(p, 0o600)
    with open(p, encoding='utf-8') as f:
        return f.read().strip()


def _days(v):
    try:
        return max(0, min(366, int(v or 0)))
    except (TypeError, ValueError):
        return 0


def safe(fn):
    def run(b):
        try:
            return fn(b)
        except ValueError as e:
            return {'error': str(e)}
    return run


ROUTES = {'/api/crm': lambda _: workcrm.state(), '/api/crm/deal': safe(workcrm.deal_save),
          '/api/crm/deal/delete': safe(workcrm.deal_delete),
          '/api/crm/import': safe(lambda b: workcrm.deals_import(b.get('rows') or [])),
          '/api/crm/board': lambda b: workcrm.board(str(b.get('manager') or ''), str(b.get('group') or ''), str(b.get('client') or '')[:60],
                                                   str(b.get('ctype') or ''), _days(b.get('days'))), '/api/crm/reopen': safe(workcrm.reopen),
          '/api/crm/seed': safe(lambda _: workcrm.deals_from_reminders()),
          '/api/crm/call': safe(workcrm.call_add), '/api/crm/task': safe(workcrm.task_save),
          '/api/crm/task/delete': safe(workcrm.task_delete),
          '/api/state': api_state, '/api/query': api_query, '/api/cut': api_cut, '/api/stock': api_stock,
          '/api/stock/add': api_stock_add, '/api/stock/remove': api_stock_remove, '/api/ask': api_ask,
          '/api/questions': api_questions, '/api/dialogs': api_dialogs, '/api/cards': api_cards,
          '/api/managers': lambda _: (lambda r: {'rows': r, 'notes': core.manager_notes(r)})(core.manager_stats()), '/api/home': api_home, '/api/reminders': lambda _: core.reminders(),
          '/api/clients': lambda _: clients.build(core.load('applications')),
          '/api/client': lambda b: clients.card(core.load('applications'), str(b.get('id', ''))),
          '/api/deals': lambda b: clients.deals(core.load('applications'), str(b.get('manager', ''))),
          '/api/closed': api_closed, '/api/reset': api_reset,
          '/api/inbox': lambda _: workcrm.inbox_list(), '/api/inbox/add': safe(api_inbox_add),
          '/api/inbox/done': safe(workcrm.inbox_done),
          '/api/reports': api_reports,
          '/api/orders': lambda _: dict(orders.summary(), materials=[{'id': m['id'], 'name': m['название'], 'price': m['цена_за_м2_тг']} for m in orders.materials()]),
          '/api/order': lambda b: orders.order(str(b.get('no') or '')), '/api/order/calc': safe(orders.calc),
          '/api/channels': lambda _: channels.public(), '/api/channels/save': safe(channels.update)}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype='application/json; charset=utf-8', extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        if 'Cache-Control' not in (extra or {}):
            self.send_header('Cache-Control', 'no-store')
        for k, v in HEADERS.items():
            self.send_header(k, v)
        if ctype.startswith('text/html'):
            self.send_header('Content-Security-Policy', CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def foreign(self):
        """Запрос пришёл не со страницы программы: с другого сайта или по чужому адресу."""
        if self.headers.get('Host', '') not in HOSTS:
            return True
        origin = self.headers.get('Origin')
        if origin and origin not in ORIGINS:
            return True
        return self.headers.get('Sec-Fetch-Site', 'same-origin') not in ('same-origin', 'none')

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/hook/meta':     # кабинет Meta проверяет адрес: отвечаем только на верное слово проверки
            challenge = channels.meta_verify(parse_qs(u.query))
            if challenge is None:
                return self.send(403, {'error': 'Неверное слово проверки.'})
            return self.send(200, challenge, 'text/plain; charset=utf-8')
        if self.foreign():
            return self.send(403, {'error': 'Запрос отклонён: он пришёл не со страницы программы.'})
        if u.path in ('/', '/index.html'):
            with open(os.path.join(core.HERE, 'index.html'), 'rb') as f:
                return self.send(200, f.read(), 'text/html; charset=utf-8')
        if u.path.startswith('/fonts/'):     # шрифт программы лежит рядом с ней, из интернета ничего не грузится
            name = u.path.split('/')[-1]
            p = os.path.join(core.HERE, 'fonts', name)
            if re.fullmatch(r'manrope-[a-z-]+-\d{3}-normal\.woff2', name) and os.path.exists(p):
                with open(p, 'rb') as f:
                    return self.send(200, f.read(), 'font/woff2', {'Cache-Control': 'public, max-age=604800'})
            return self.send(404, {'error': 'нет такого файла'})
        if u.path.startswith('/download/'):
            name = unquote(u.path.split('/')[-1])
            folder = 'closed_run' if parse_qs(u.query).get('closed') else 'out'
            p = os.path.join(core.ROOT, folder, name)
            if name in DOWNLOADS and os.path.exists(p):
                with open(p, 'rb') as f:
                    return self.send(200, f.read(), 'text/csv; charset=utf-8', {'Content-Disposition': f'attachment; filename="{name}"'})
            return self.send(404, {'error': 'Файл ещё не создан.'})
        if u.path in WRITES:
            return self.send(405, {'error': 'Это действие выполняется только со страницы программы.'})
        if u.path in ROUTES:
            return self.call(u.path, {})
        self.send(404, {'error': 'нет такой страницы'})

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == '/hook/meta':     # сообщения WhatsApp и Instagram: принимаем только с подписью Meta
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                n = -1
            if n < 0 or n > 1_000_000:
                return self.send(400, {'error': 'Неверный запрос.'})
            raw = self.rfile.read(n)
            sign = self.headers.get('X-Hub-Signature-256')
            if not channels.meta_signed(raw, sign, channels.load()):
                return self.send(403, {'error': 'Подпись не принята.'})
            threading.Thread(target=channels.meta_handle, args=(raw, sign, incoming), daemon=True).start()
            return self.send(200, {'ok': True})
        if self.foreign():
            return self.send(403, {'error': 'Запрос отклонён: он пришёл не со страницы программы.'})
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if n < 0:
            return self.send(400, {'error': 'Неверный запрос.'})
        if n > MAX_BODY:
            return self.send(413, {'error': 'Файл слишком большой.'})
        raw = self.rfile.read(n)
        if u.path == '/api/upload':
            q = parse_qs(u.query)
            return self.upload(q.get('kind', [''])[0], raw, bool(q.get('closed')), q.get('name', [''])[0])
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            return self.send(415, {'error': 'Неверный запрос.'})
        try:
            body = json.loads(raw.decode('utf-8') or '{}')
        except ValueError:
            return self.send(400, {'error': 'Неверный запрос.'})
        if not isinstance(body, dict):
            return self.send(400, {'error': 'Неверный запрос.'})
        if u.path == '/api/inbox/hook':   # вход для чат-ботов: только с ключом и только как заявка из мессенджера
            if not hmac.compare_digest(self.headers.get('X-KSM-Key', '').encode(), hook_key().encode()):
                return self.send(401, {'error': 'Неверный ключ.'})
            if body.get('source') == 'Вручную':
                body['source'] = 'Сайт'
            body.setdefault('source', 'Сайт')
            return self.call('/api/inbox/add', body)
        if u.path in ROUTES:
            return self.call(u.path, body)
        self.send(404, {'error': 'нет такой страницы'})

    def call(self, route, body):
        try:
            if route in ('/api/cut', '/api/cards', '/api/home'):
                res = ROUTES[route](body)      # долгий расчёт не должен блокировать остальные вкладки
            else:
                with LOCK:
                    res = ROUTES[route](body)
            self.send(200, res)
        except Exception:  # менеджер видит понятное сообщение; подробности остаются в окне запуска
            traceback.print_exc()
            self.send(500, {'error': 'Не получилось выполнить действие. Проверьте загруженные файлы и попробуйте ещё раз.'})

    def upload(self, kind, raw, closed, name):
        if kind not in UPLOAD_HEAD:
            return self.send(400, {'error': 'Неизвестный тип файла.'})
        try:
            text = raw.decode('utf-8-sig')
            rows = list(csv.DictReader(io.StringIO(text)))
        except Exception:
            return self.send(400, {'error': 'Файл не читается. Нужен CSV в кодировке UTF-8.'})
        head = rows[0].keys() if rows else []
        miss = [c for c in UPLOAD_HEAD[kind] if c not in head]
        if miss:
            return self.send(400, {'error': 'В файле нет колонок: ' + ', '.join(miss) + '. Проверьте, что выбран нужный файл.'})
        with LOCK:
            if closed:
                d = os.path.join(core.ROOT, 'closed_in')
                os.makedirs(d, exist_ok=True)
                prefix = 'applications' if kind == 'applications_new' else kind
                for f in os.listdir(d):
                    if f.startswith(prefix):
                        os.remove(os.path.join(d, f))
                p = os.path.join(d, f'{prefix}_closed.csv')
            else:
                p = core.path(kind)
            with open(p, 'w', encoding='utf-8', newline='') as f:
                f.write(text)
        self.send(200, {'ok': True, 'rows': len(rows)})


if __name__ == '__main__':
    core.init()
    url = f'http://localhost:{PORT}'
    try:
        srv = ThreadingHTTPServer(('127.0.0.1', PORT), H)
    except OSError:
        print(f'Порт {PORT} занят: программа, скорее всего, уже запущена. Открываю {url}. '
              'Если страница не открылась, закройте другое окно программы и запустите её снова.')
        if not os.environ.get('NO_BROWSER'):
            webbrowser.open(url)
        sys.exit(0)
    cut_async()
    threading.Thread(target=channels.telegram_loop, args=('telegram', channels.client_handler(incoming)), daemon=True).start()
    threading.Thread(target=channels.telegram_loop, args=('managers', channels.manager_handler(manager_command)), daemon=True).start()
    print(f'KSM: страница менеджера открыта на {url}  (остановить: Ctrl+C)')
    if not os.environ.get('NO_BROWSER'):
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nостановлено')
