#!/usr/bin/env python3
"""Мессенджеры: приём сообщений клиентов из Telegram, WhatsApp и Instagram и ответ по прайсу.

Только стандартная библиотека Python. Пока токены не введены, модуль ничего не делает и в интернет не ходит.

- Telegram: программа сама спрашивает у Telegram новые сообщения (нужен только токен бота).
- WhatsApp и Instagram: Meta присылает сообщения на адрес /hook/meta. Для этого у компьютера должен быть
  адрес в интернете (например, через туннель). Подлинность каждого сообщения проверяется подписью.

Токены лежат в файле workdata/channels.json на этом компьютере и на страницу целиком не возвращаются.
Телефон клиента не сохраняется: он нужен только чтобы отправить ответ.
"""
import hashlib, hmac, json, os, secrets, threading, time, urllib.error, urllib.parse, urllib.request

import core

PATH = os.path.join(core.WORK, 'channels.json')
# Адреса сервисов. Переменные окружения нужны только для проверки на имитации.
TG_API = os.environ.get('KSM_TG_API', 'https://api.telegram.org')
META_API = os.environ.get('KSM_META_API', 'https://graph.facebook.com/v21.0')
FIELDS = {'telegram': ['token'], 'whatsapp': ['token', 'phone_id', 'secret'], 'instagram': ['token', 'secret'],
          'managers': ['token']}
NAMES = {'telegram': 'Telegram', 'whatsapp': 'WhatsApp', 'instagram': 'Instagram', 'managers': 'Бот для менеджеров (Telegram)'}
STATUS = {k: {'ok': False, 'note': '', 'got': 0, 'sent': 0} for k in FIELDS}
LOCK = threading.Lock()
MAX_TEXT = 500


def load():
    try:
        with open(PATH, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    for k in FIELDS:
        d.setdefault(k, {})
    d.setdefault('auto_reply', True)
    d['managers'].setdefault('chats', [])
    if not d.get('verify') or not d.get('pin'):
        d.setdefault('verify', secrets.token_urlsafe(16))   # слово, которое вводят в кабинете Meta
        d.setdefault('pin', f'{secrets.randbelow(900000) + 100000}')   # код, по которому менеджер входит в бота
        d['verify'] = d['verify'] or secrets.token_urlsafe(16)
        d['pin'] = d['pin'] or f'{secrets.randbelow(900000) + 100000}'
        save(d)
    return d


def save(d):
    os.makedirs(core.WORK, exist_ok=True)
    tmp = PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, PATH)


def ready(d, ch):
    return all(d[ch].get(f) for f in FIELDS[ch])


def _mask(v):
    return ('•' * 6 + (v[-4:] if len(v) > 8 else '')) if v else ''


def public():
    """Состояние каналов для страницы. Токены показываются только последними четырьмя знаками."""
    d = load()
    out = {'auto_reply': bool(d['auto_reply']), 'verify': d['verify'], 'hook': '/hook/meta', 'channels': [],
           'pin': d['pin'], 'managers_n': len(d['managers']['chats'])}
    for ch in FIELDS:
        st = STATUS[ch]
        out['channels'].append({'id': ch, 'name': NAMES[ch], 'ready': ready(d, ch), 'ok': st['ok'], 'note': st['note'],
                                'got': st['got'], 'sent': st['sent'],
                                'fields': {f: _mask(d[ch].get(f, '')) for f in FIELDS[ch]}})
    return out


def update(b):
    """Сохраняет введённые токены. Пустое поле оставляет прежнее значение, «clear» стирает канал."""
    with LOCK:
        d = load()
        for ch in FIELDS:
            new = b.get(ch) if isinstance(b.get(ch), dict) else {}
            if new.get('clear'):
                d[ch] = {'chats': []} if ch == 'managers' else {}
                STATUS[ch].update(ok=False, note='')
                continue
            for f in FIELDS[ch]:
                v = str(new.get(f) or '').strip()
                if v:
                    if len(v) > 600 or any(c.isspace() for c in v):
                        raise ValueError('Токен не должен содержать пробелов и переносов строк.')
                    d[ch][f] = v
        if d['managers'].get('token') and d['managers'].get('token') == d['telegram'].get('token'):
            raise ValueError('Для менеджеров нужен отдельный бот: этот токен уже занят ботом для клиентов.')
        if 'auto_reply' in b:
            d['auto_reply'] = bool(b['auto_reply'])
        save(d)
    return public()


def _call(url, data=None, token=None, timeout=35):
    """Запрос к сервису мессенджера. Разрешены только адреса Telegram и Meta."""
    if not url.startswith((TG_API + '/', META_API + '/')):
        raise ValueError('Адрес не разрешён.')
    head = {'Content-Type': 'application/json'}
    if token:
        head['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers=head)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(2_000_000).decode('utf-8') or '{}')


def _fail(ch, e):
    code = getattr(e, 'code', None)
    STATUS[ch].update(ok=False, note='Токен не принят сервисом.' if code in (401, 403, 404) else 'Нет связи с сервисом, пробую снова.')


# ---------- Telegram: программа сама забирает новые сообщения

def telegram_loop(ch, handler, stop=None):
    """Опрос одного бота. ch: 'telegram' (клиенты) или 'managers'. handler(chat, who, text, reply)."""
    offset, seen_token = 0, None
    while not (stop and stop.is_set()):
        token = load()[ch].get('token')
        if not token:
            STATUS[ch].update(ok=False, note='')
            seen_token = None
            time.sleep(3)
            continue
        base = f'{TG_API}/bot{token}'
        try:
            if token != seen_token:
                me = _call(base + '/getMe', timeout=15).get('result', {})
                STATUS[ch].update(ok=True, note='Бот @' + str(me.get('username', ''))[:40])
                seen_token, offset = token, 0
            res = _call(f'{base}/getUpdates?timeout=25&offset={offset}&allowed_updates=%5B%22message%22%5D').get('result', [])
            for u in res:
                offset = max(offset, int(u.get('update_id', 0)) + 1)
                m = u.get('message') or {}
                text, chat = m.get('text'), (m.get('chat') or {}).get('id')
                if not text or chat is None:
                    continue
                who = (m.get('from') or {}).get('first_name') or ''
                STATUS[ch]['got'] += 1
                try:
                    handler(chat, str(who)[:60], str(text)[:MAX_TEXT], _guard(ch, _sender(ch, base, chat)))
                except Exception as e:      # одно плохое сообщение не должно останавливать приём остальных
                    print('мессенджеры: сообщение не обработано:', type(e).__name__)
        except (urllib.error.URLError, OSError, ValueError) as e:
            seen_token = None
            _fail(ch, e)
            time.sleep(5)


def _sender(ch, base, chat):
    def reply(t):
        _call(base + '/sendMessage', {'chat_id': chat, 'text': str(t)[:3500]}, timeout=15)
        STATUS[ch]['sent'] += 1
    return reply


def client_handler(on_message):
    def run(chat, who, text, reply):
        if text.startswith('/start'):
            return reply('Здравствуйте! Это KSM КазСтеклоМонтаж. Напишите, какое стекло или зеркало и какого размера вам нужно.')
        on_message('Telegram', who or 'Клиент из Telegram', text, reply)
    return run


MANAGER_HELP = ('Что я умею:\n• размер и материал, например «зеркало 4 мм 500 на 500»: найду остаток, ячейку и цену\n'
                '• «заявки»: новые заявки клиентов\n• «взял Q0005»: взять заявку в работу\n• «задачи»: что нужно сделать сегодня\n'
                'О каждой новой заявке из мессенджеров сообщу сам.')


def manager_handler(on_manager):
    """Бот для своих: отвечает только тем, кто ввёл код со вкладки «Мессенджеры»."""
    def run(chat, who, text, reply):
        with LOCK:
            d = load()
            known = chat in d['managers']['chats']
            if text.startswith('/start'):
                code = text[6:].strip()
                if hmac.compare_digest(code.encode(), d['pin'].encode()):
                    if not known:
                        d['managers']['chats'] = (d['managers']['chats'] + [chat])[-50:]
                        save(d)
                    return reply('Готово, вы подключены. ' + MANAGER_HELP)
                if not known:
                    return reply('Это бот для менеджеров KSM. Чтобы войти, напишите: /start и код со вкладки «Мессенджеры» в программе.')
                return reply(MANAGER_HELP)
        if not known:
            return reply('Нет доступа. Напишите: /start и код со вкладки «Мессенджеры» в программе.')
        reply(on_manager(text) or MANAGER_HELP)
    return run


def notify_managers(text):
    """Сообщение всем подключённым менеджерам. Если бота нет или связь пропала, ничего не ломается."""
    d = load()
    token = d['managers'].get('token')
    if not token:
        return
    for chat in d['managers']['chats']:
        _guard('managers', _sender('managers', f'{TG_API}/bot{token}', chat))(text)


def _safe(on_message, source, who, text, reply):
    try:
        on_message(source, str(who)[:60], str(text)[:MAX_TEXT], reply)
    except Exception as e:      # одна плохая заявка не должна останавливать приём остальных
        print('мессенджеры: сообщение не обработано:', type(e).__name__)


# ---------- WhatsApp и Instagram: Meta присылает сообщения на /hook/meta

def meta_verify(query):
    """Проверка адреса из кабинета Meta: возвращает присланное число, если слово проверки совпало."""
    d = load()
    token = (query.get('hub.verify_token') or [''])[0]
    if (query.get('hub.mode') or [''])[0] == 'subscribe' and hmac.compare_digest(token.encode(), d['verify'].encode()):
        return (query.get('hub.challenge') or [''])[0][:200]
    return None


def meta_signed(raw, header, d):
    """Сообщение подписано секретом приложения Meta. Без секрета или с чужой подписью не принимается."""
    for ch in ('whatsapp', 'instagram'):
        secret = d[ch].get('secret')
        if secret:
            good = 'sha256=' + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
            if hmac.compare_digest(good.encode(), str(header or '').encode()):
                return True
    return False


def meta_handle(raw, header, on_message):
    d = load()
    if not meta_signed(raw, header, d):
        return False
    try:
        body = json.loads(raw.decode('utf-8'))
    except ValueError:
        return True
    kind = body.get('object') if isinstance(body, dict) else None
    for entry in (body.get('entry') or []) if isinstance(body, dict) else []:
        if kind == 'whatsapp_business_account' and ready(d, 'whatsapp'):
            for ch in entry.get('changes') or []:
                v = ch.get('value') or {}
                names = {c.get('wa_id'): (c.get('profile') or {}).get('name') for c in v.get('contacts') or []}
                for m in v.get('messages') or []:
                    if m.get('type') != 'text':
                        continue
                    to, text = m.get('from'), (m.get('text') or {}).get('body')
                    STATUS['whatsapp'].update(ok=True, note='Сообщения приходят.')
                    STATUS['whatsapp']['got'] += 1

                    def reply(t, to=to, c=d['whatsapp']):
                        _call(f"{META_API}/{urllib.parse.quote(c['phone_id'])}/messages",
                              {'messaging_product': 'whatsapp', 'to': to, 'type': 'text', 'text': {'body': t}}, c['token'], 15)
                        STATUS['whatsapp']['sent'] += 1
                    _safe(on_message, 'WhatsApp', names.get(to) or 'Клиент из WhatsApp', text or '', _guard('whatsapp', reply))
        elif kind == 'instagram' and ready(d, 'instagram'):
            for m in entry.get('messaging') or []:
                msg = m.get('message') or {}
                if msg.get('is_echo') or not msg.get('text'):
                    continue
                to = (m.get('sender') or {}).get('id')
                STATUS['instagram'].update(ok=True, note='Сообщения приходят.')
                STATUS['instagram']['got'] += 1

                def reply(t, to=to, c=d['instagram']):
                    _call(f'{META_API}/me/messages', {'recipient': {'id': to}, 'message': {'text': t}}, c['token'], 15)
                    STATUS['instagram']['sent'] += 1
                _safe(on_message, 'Instagram', 'Клиент из Instagram', msg['text'], _guard('instagram', reply))
    return True


def _guard(ch, reply):
    def run(t):
        try:
            reply(t)
        except (urllib.error.URLError, OSError, ValueError) as e:
            _fail(ch, e)
    return run
