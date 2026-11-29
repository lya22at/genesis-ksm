#!/usr/bin/env python3
"""Ассистент KSM: отвечает только по базе знаний ksm_knowledge_base.json.

Запуск: python3 assistant.py ksm_knowledge_base.json questions.csv answers.csv
Языковая модель не используется: товар находится по словам вопроса, цена и расчёт берутся
из базы кодом. Если в вопросе есть слово, которого ассистент не понимает, или позиции нет
в базе, вопрос передаётся менеджеру. Поэтому ассистент не может выдумать цену, срок или скидку.
"""
import csv, json, re, sys

ENDINGS = ['ого', 'ому', 'его', 'ему', 'ыми', 'ими', 'ами', 'ями', 'ое', 'ее', 'ой', 'ая', 'ую', 'ые', 'ие', 'ых', 'их', 'ым', 'им', 'ом', 'ем',
           'ый', 'ий', 'ам', 'ям', 'ах', 'ях', 'ов', 'ев', 'ей', 'а', 'я', 'у', 'ю', 'ы', 'и', 'е', 'о', 'ь', 'й']
ALIAS = {'бронзов': 'бронз', 'закален': 'кален', 'закаленн': 'кален', 'каленн': 'кален', 'прозрачн': 'прозрачн',
         'зеркальн': 'зеркал', 'стекольн': 'стекл', 'сер': 'сер', 'черн': 'черн', 'бел': 'бел', 'рифлен': 'рифлен',
         'рифленн': 'рифлен', 'петл': 'петл', 'петел': 'петл', 'миллиметр': 'мм', 'миллиметров': 'мм'}

# слова, которые ассистент понимает помимо названий товаров
VOCAB = set('''сколько стоит стоить стоят стоила стоимость цена цену цены цен ценой ценам ценник почем какая какой какую
какова каков какие за квадратный квадрат кв м квметр метр метра целого целый целым лист листа листом листы листов
нужно нужен нужна нужны надо хочу хотим хотел хотела размер размером размеры размера размерами мм см по цене это будет
будут в розницу розница розничная розничной при заказе заказа заказ от штук штуки шт штука оптом опт оптовая и на с у
вас вы мне нам подскажите расскажите сообщите назовите напишите скажите пожалуйста здравствуйте привет добрый день
вечер утро спасибо а же ли кусок куска деталь детали посчитайте рассчитайте расчет выйдет выйдут обойдется обойдутся
купить заказать интересует интересуют ваш ваша ваше ваши такой такое такая такого для из под стекло стекла стекол тг
тенге если брать возьму предварительно примерно около можно узнать прайс прайсу один одна одну одного мой моя моего
ко до х то бы итого всего вместе сумма сумму общая общую штуку каждый каждая единицу единица сейчас'''.split())
# слова, по которым понятно, что клиент спрашивает именно цену
PRICE_WORDS = ('скольк', 'стои', 'стоя', 'стоимост', 'цен', 'почем', 'прайс', 'обойд', 'выйд', 'посчит', 'рассчит', 'расчет')


def norm(t):
    t = t.lower().replace('ё', 'е')
    t = t.replace('м²', 'м2').replace('кв.м', 'м2').replace('кв. м', 'м2').replace('кв м', 'м2')
    return re.sub(r'\bм2\b', 'квметр', t)


def stem(w):
    if w.isdigit() or len(w) <= 3:
        return w
    for e in ENDINGS:
        if w.endswith(e) and len(w) - len(e) >= 3:
            w = w[:-len(e)]
            break
    return ALIAS.get(w, w)


def toks(t):
    return [stem(w) for w in re.findall(r'[a-zа-я]+|\d+', norm(t))]


VOCAB_ST = {stem(w) for w in VOCAB}
SHEETS = {(3210, 2250), (2750, 1605)}


def money(x):
    return f'{int(round(x)):,}'.replace(',', ' ') + ' тг'


class KB:
    def __init__(self, path):
        with open(path, encoding='utf-8') as f:
            self.raw = json.load(f)
        self.items = []
        for it in self.raw['товары']:
            name = it['название']
            tk = toks(name)
            opt = set()
            if ' / ' in name:  # «чёрный / белый»: достаточно назвать один вариант
                parts = name.split(' / ')
                opt |= set(toks(parts[0])[-1:]) | set(toks(parts[1]))
            if 'лист' in tk and it['вид'] == 'material':
                opt.add('лист')
            alt = [toks(a) for a in re.findall(r'\(([^)]+)\)', name)]  # «(лупа)», «(петля)»: второе название
            req = [t for t in tk if t not in opt]
            for a in alt:
                opt |= set(a)
                req = [t for t in req if t not in a]
            if it['вид'] == 'material' and 'стекл' in req and len(req) > 1:
                req = [t for t in req if t != 'стекл']      # «серое 8 мм» и «стекло серое 8 мм»: одно и то же
            self.items.append({'it': it, 'toks': tk, 'req': req, 'opt': opt, 'alt': alt})
        self.rules = {r['id']: r['правило'] for r in self.raw['правила']}
        edge = self.rules.get('r4', '')
        self.edge = {int(a): int(b) for a, b in re.findall(r'(\d+)\s*мм\s*[—-]\s*(\d+)\s*₸', edge)}
        m = re.search(r'модели\s+(AB\d+)\s+в каталоге нет', self.rules.get('r6', ''), re.I)
        self.no_model = m.group(1).upper() if m else None

    def match(self, qt):
        """Товары, все обязательные слова названия которых есть в вопросе; берём самые длинные названия."""
        qs = set(qt)
        full = [x for x in self.items if all(t in qs for t in x['req'])]
        if not full:  # второе название в скобках, например «лупа»
            full = [x for x in self.items if any(a and all(t in qs for t in a) for a in x['alt'])]
            if len(full) == 1 or len({tuple(x['req']) for x in full}) == 1:
                return full
            return []
        mx = max(len(x['req']) for x in full)
        best = [x for x in full if len(x['req']) == mx]
        return best if len(best) == 1 else []     # два разных товара сразу: такой позиции в базе нет


TO_MANAGER = 'Этого нет в моей базе, уточню у менеджера и вернусь с ответом.'


def find_dims(q):
    """Размеры детали в мм: пары чисел через ×, кроме размеров листа."""
    out = []
    for m in re.finditer(r'(\d+(?:[.,]\d+)?)\s*(мм|см|м)?\s*(?:[x×х*]|на)\s*(\d+(?:[.,]\d+)?)\s*(мм|см|м\b)?(?!\s*[x×х*]\s*\d)', norm(q)):
        if re.match(r'\s*[x×х*]\s*$', norm(q)[max(0, m.start() - 3):m.start()]):
            continue
        a, b = float(m.group(1).replace(',', '.')), float(m.group(3).replace(',', '.'))
        unit = m.group(4) or m.group(2) or 'мм'
        k = {'мм': 1, 'см': 10, 'м': 1000}[unit.strip()]
        a, b = a * k, b * k
        out.append((a, b, m.group(0)))
    return out


def answer(kb, q):
    """Возвращает (текст ответа, тип). Тип: price | compute | hardware | rule | manager."""
    n = norm(q)
    qt = toks(q)
    qs = set(qt)

    words = re.findall(r'[a-zа-я]+|\d+', n)

    def has(*stems):
        return any(any(t.startswith(s) for t in words) for s in stems)

    # 1. правила работы
    if has('скидк', 'акци', 'дешевл', 'подешевл', 'уступ', 'промокод', 'бонус', 'распродаж'):
        return 'Скидок и акций я не обещаю: условия называет только менеджер. Передам ему ваш запрос.', 'rule'
    if has('монтаж', 'установ', 'приед', 'повес', 'смонтир', 'выезд'):
        return 'Монтаж мы не выполняем: только стекло, зеркала, фурнитура и профили. Остальное подскажет менеджер.', 'rule'
    if has('оплат', 'каспи', 'kaspi', 'карт', 'рассрочк', 'наличн', 'доставк', 'привез', 'привоз', 'самовывоз', 'счет'):
        return 'Оплата на сайте не принимается: оплату, Kaspi и доставку согласует менеджер. Передам ему ваш вопрос.', 'rule'
    m = re.search(r'\bab\s?-?(\d{3,4})\b', n)
    if m:
        code = 'AB' + m.group(1)
        if kb.no_model and code == kb.no_model:
            return 'Такой модели в каталоге нет. Уточню у менеджера, что можно предложить взамен.', 'manager'
        return 'Цены на модели зеркал этой серии в базе не указаны: стоимость рассчитает менеджер. Передам ему запрос.', 'manager'
    if has('фацет'):
        return 'Цену фацета называет менеджер, в моей базе её нет. Уточню у менеджера.', 'manager'
    if has('налич', 'срок', 'когда', 'быстро', 'готов', 'сегодня', 'завтра', 'склад', 'имеет', 'быва') or re.search(r'\bесть\b', n):
        return 'Наличие и сроки без проверки склада не подтверждаю. Уточню у менеджера и вернусь с ответом.', 'manager'

    dims = [d for d in find_dims(q) if (int(d[0]), int(d[1])) not in SHEETS]
    part = dims[0] if dims else None

    # 2. обработка кромки
    if has('кромк'):
        th = re.search(r'(\d+)\s*мм', re.sub(r'\d+\s*[x×х*]\s*\d+\s*мм', '', n))
        if th and int(th.group(1)) in kb.edge:
            p = kb.edge[int(th.group(1))]
            txt = f'Евро-кромка на {th.group(1)} мм: {money(p)} за метр.'
            if part:
                per = 2 * (part[0] + part[1]) / 1000
                txt += f' На деталь {part[0]:.0f}×{part[1]:.0f} мм периметр {per:.2f} м'.replace('.', ',') + f', кромка {money(per * p)}. Расчёт предварительный, стоимость подтвердит менеджер.'
            return txt, 'price'
        return 'Цену кромки для такой толщины называет менеджер, в моей базе её нет. Уточню у менеджера.', 'manager'

    # 3. товар
    found = kb.match(qt)
    if not found and {'зеркал', '4', 'мм'} <= qs:
        found = [x for x in kb.items if x['it']['id'].startswith('zerkalo-4-list')]
    if not found:
        return TO_MANAGER, 'manager'

    # все ли слова вопроса понятны
    known = set(VOCAB_ST)
    for x in found:
        known |= set(x['toks'])
    rest = n
    for d in find_dims(q):
        rest = rest.replace(d[2], ' ')
    qty = None
    mq = re.search(r'(?<!от )\b(\d+)\s*(шт|штук)', rest)
    if mq:
        qty = int(mq.group(1))
    rest = re.sub(r'\b\d+\s*(шт|штук)\w*', ' ', rest)
    n_sheets = None
    ms = re.search(r'\b(\d+)\s+лист', rest)                      # «3 листа»
    if ms:
        n_sheets = int(ms.group(1))
        rest = rest[:ms.start()] + ' лист' + rest[ms.end():]
    area_q = None
    ma = re.search(r'\b(\d+(?:[.,]\d+)?)\s*(?:квметр|кв\b|квадрат)', rest)   # «2 м²»
    if ma:
        area_q = float(ma.group(1).replace(',', '.'))
        rest = rest[:ma.start()] + ' квметр' + rest[ma.end():]
    rest_t = toks(rest)
    unknown = [t for t in rest_t if t not in known]
    hardware = all(x['it']['вид'] == 'hardware' for x in found)
    if (hardware and qty is None and len(unknown) == 1 and unknown[0].isdigit()
            and not re.search(rf'\b{unknown[0]}\s*(мм|см|м|вт)\b', rest)):     # «10 мм» это размер, а не количество
        qty, unknown = int(unknown[0]), []                         # «50 полкодержателей»
    if unknown:
        return TO_MANAGER, 'manager'
    # цену называем, только если спросили цену (или прислали одно название товара или размеры)
    prod = set()
    for x in found:
        prod |= set(x['toks'])
    extra = [t for t in rest_t if t not in prod]
    if extra and not has(*PRICE_WORDS) and not part and qty is None and n_sheets is None and area_q is None:
        return TO_MANAGER, 'manager'

    lines = []
    kind = 'price'
    for x in found:
        it = it_ = x['it']
        name = it['название']
        if it['вид'] == 'hardware':
            kind = 'hardware'
            r, o = it.get('цена_розница_тг'), it.get('цена_от_100_шт_тг')
            if r is None:
                return TO_MANAGER, 'manager'
            s = f'{name}: в розницу {money(r)} за штуку'
            s += f', при заказе от 100 штук {money(o)}.' if o is not None else '. Цены от 100 штук в базе нет, её уточнит менеджер.'
            if qty:
                unit = o if (qty >= 100 and o is not None) else r
                s += f' За {qty} шт: {money(qty * unit)}, предварительно.'
            lines.append(s)
            continue
        pm, ps = it.get('цена_за_м2_тг'), it.get('цена_листа_тг')
        if part:
            if pm is None:
                return 'Цены за м² на эту позицию в базе нет, стоимость по размерам рассчитает менеджер. Уточню у менеджера.', 'manager'
            area = part[0] * part[1] / 1e6
            a = f'{area:.3f}'.rstrip('0').rstrip('.').replace('.', ',')
            lines.append(f'{name}, {part[0]:.0f}×{part[1]:.0f} мм: {a} м² × {money(pm)} = {money(area * pm)}.')
            kind = 'compute'
            continue
        if area_q is not None:
            if pm is None:
                return 'Цены за м² на эту позицию в базе нет. Уточню у менеджера.', 'manager'
            a = f'{area_q:g}'.replace('.', ',')
            lines.append(f'{name}: {a} м² × {money(pm)} = {money(area_q * pm)}.')
            kind = 'compute'
            continue
        if n_sheets is not None:
            if ps is None:
                return 'Цены за лист на эту позицию в базе нет. Уточню у менеджера.', 'manager'
            lines.append(f'{name}: лист {money(ps)}, за {n_sheets} шт. {money(n_sheets * ps)}.')
            kind = 'compute'
            continue
        sheet_first = qt.count('лист') > x['toks'].count('лист') and len(found) == 1
        want_m2 = has('квметр', 'квадратн', 'метр') or bool(re.search(r'за\s+(кв|м\b)', n))
        if pm is None and ps is None:
            return TO_MANAGER, 'manager'
        if sheet_first and ps is None:
            return 'Цены за лист на эту позицию в базе нет. Уточню у менеджера.', 'manager'
        if want_m2 and not sheet_first and pm is None:
            return 'Цены за м² на эту позицию в базе нет. Уточню у менеджера.', 'manager'
        bits = []
        if pm is not None:
            bits.append(f'{money(pm)} за м²')
        if ps is not None:
            bits.append(f'целый лист {money(ps)}')
        if sheet_first:
            bits.reverse()
        lines.append(f'{name}: ' + ', '.join(bits) + '.')
    txt = ' '.join(lines)
    if kind == 'compute':
        txt += ' Расчёт предварительный, окончательную стоимость подтвердит менеджер.'
    elif len(found) > 1:
        txt += ' Уточните, какой вариант нужен.'
    return txt, kind


def run(kb_path, q_path, out_path):
    kb = KB(kb_path)
    with open(q_path, encoding='utf-8-sig') as f:
        qs = list(csv.DictReader(f))
    with open(out_path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['id', 'answer'])
        for r in qs:
            try:
                a = answer(kb, r.get('question') or '')[0]
            except Exception:
                a = TO_MANAGER      # непонятная строка: не угадываем, передаём менеджеру
            w.writerow([r.get('id', ''), a])
    return len(qs)


if __name__ == '__main__':
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)
    print('ответов:', run(*sys.argv[1:4]), '->', sys.argv[3])
