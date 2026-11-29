#!/usr/bin/env python3
"""Собирает презентацию защиты из одного описания слайдов.

Запуск:  python3 docs/deck/build.py                     (числа проверки организаторов пока пустые)
         python3 docs/deck/build.py 61.2 0 1234567      (доля в процентах, число ошибок, сумма в тенге)

Создаёт рядом: ksm-pitch.md (исходник в формате Marp), ksm-pitch.html (один файл, работает без интернета),
ksm-pitch.pdf (если на компьютере есть Chrome или Edge).
Клавиши в HTML: стрелки или пробел листают, N показывает заметки докладчика, F на весь экран.
"""
import base64, html, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FONTS = os.path.join(ROOT, 'code', 'fonts')
sp = lambda n: f'{int(n):,}'.replace(',', ' ')
a = sys.argv[1:]
SHARE = a[0].replace('.', ',') if len(a) > 0 else '[__]'
ERRS = a[1] if len(a) > 1 else '[__]'
MONEY = sp(a[2]) if len(a) > 2 else '[__]'
try:
    CLOSE = len(a) > 0 and abs(float(a[0].replace(',', '.')) - 59.11) < 3
except ValueError:
    CLOSE = False
THIRD = ('Без подгонки', f'На новых данных {SHARE} %, на открытых было 59,11 %.') if (CLOSE or not a) else \
        ('Те же правила', 'Результат другой, потому что в новых данных другие размеры деталей.')

# Каждый слайд: палитра, вид, кто говорит, заголовок, содержимое, заметки (главная мысль, с чего начать, тезисы, переход).
S = [
 dict(p='navy', kind='title', who='Первый', h='Деньги KSM лежат на стеллажах',
      sub='Программа для менеджера: находит остаток стекла, называет цену из прайса, подсказывает, кому напомнить.',
      foot='Команда Triple Trouble · GENESIS HACKATHON 2026 · кейс KSM КазСтеклоМонтаж',
      n=('Задачу не пересказываем: её уже слышали пять раз. Одно предложение о том, что сделали.',
         'Мы команда Triple Trouble. Задача у всех четырнадцати команд одна, поэтому не будем её пересказывать.',
         ['Одним предложением: программа находит остаток, называет цену из прайса, подсказывает, кому напомнить.',
          'На экране: слайд 1. Ноутбук ведёт Второй.'], 'Чем мы отличаемся.')),
 dict(p='paper', kind='reasons', who='Первый', h='Чем мы отличаемся',
      items=[('Без нейросети', 'Цену программа берёт только из прайса. Выдумать её нечем.'),
             ('Два независимых расчёта раскроя', 'Написаны отдельно, сверяются программой организаторов.'),
             ('Рабочее место, а не пять файлов', 'Заявка, сделка, календарь, склад, отчёты. Запуск двойным щелчком.')],
      n=('Три отличия, по одной фразе. Это главный слайд первой минуты.', 'Отличий три.',
         ['Без нейросети: выдумать цену нечем.', 'Два независимых расчёта.', 'Готовое рабочее место менеджера.',
          'После этого слайда Второй переключает экран на программу, вкладка «Запрос клиента».'], 'Покажем.')),
 dict(p='paper', kind='steps', who='Первый, программу показывает Второй',
      h='Одна кнопка: остаток, цена, ответ, клиент', sub='Клиент просит зеркало 500 × 500 мм.',
      items=[('1', 'Склад', 'Есть кусок: стеллаж и ячейка'), ('2', 'Цена', 'По прайсу и сколько сэкономили'),
             ('3', 'Ответ', 'Готовая фраза клиенту'), ('4', 'Заказ', 'Заказ №14705 сошёлся до тенге')],
      n=('Показываем программу вживую. Слайд нужен, только если программа не открылась.',
         'Клиент просит зеркало 500 на 500.',
         ['ПРОГРАММА, вкладка «Запрос клиента»: Второй нажимает ссылку «зеркало 500×500». На экране остаток R065, стеллаж B, ячейка 25.',
          'ПРОГРАММА, вкладка «Заказы»: Второй нажимает на номер 14705. На экране 209 168 тг и отметка «сходится».',
          'Если программа не открылась: остаться на этом слайде и рассказать по нему.',
          'После показа Первый садится за ноутбук и возвращает презентацию на слайд 4.'], 'Теперь результат.')),
 dict(p='navy', kind='big', who='Второй', label='Проверка организаторов на данных, которых мы не видели',
      h=f'{SHARE} %', sub='площади заказанных деталей вырезано из остатков, а не из нового стекла',
      foot=f'Ошибок в раскрое: {ERRS} · нового стекла не пришлось резать на {MONEY} тг',
      n=('Главное число защиты. Назвать его и сделать паузу.',
         'Организаторы проверили программу на данных, которых мы заранее не видели.',
         ['Назвать долю, число ошибок и сумму. (пауза)', 'На экране: слайд 4. Ноутбук ведёт Первый.'],
         'Почему этому числу можно верить.')),
 dict(p='paper', kind='reasons', who='Второй', h='Этому числу можно верить',
      items=[('Считали не мы', 'Число выдала программа проверки организаторов.'),
             ('Два расчёта, один результат', 'Два независимых расчёта дали 61,25 % и 61,35 %.'), THIRD],
      n=('Три причины доверия, по одной фразе на каждую.', 'Почему этому числу можно верить.',
         ['Считала программа организаторов.', 'Два расчёта, написанные независимо: 61,25 и 61,35 процента.',
          'На новых данных результат даже чуть выше, чем на открытых (59,11): ничего не подгоняли.',
          'Не говорить «потолок» и «точный перебор».'], 'И про цены.')),
 dict(p='blue', kind='data', who='Второй', h='Программа не может придумать цену',
      items=[('36 из 36', 'вопросов о ценах на открытых данных, выдумок нет'), ('50 из 50', 'учебных заказов организаторов пересчитаны до тенге'),
             ('77 %', 'клиентов из нашего списка заказывают снова. Наугад: 43 %')],
      foot='В ассистенте нет нейросети. Цена только из прайса, иначе ответ «уточню у менеджера».',
      n=('Наше главное отличие: в ассистенте нет нейросети, поэтому выдумать цену он не может.', 'И про цены.',
         ['Цена только из прайса.', 'Нет ответа: «уточню у менеджера».', '36 из 36 на открытых вопросах, выдумок ноль.'],
         'Что это даёт KSM в деньгах.')),
 dict(p='paper', kind='money', who='Третий', h='580 000 тг в месяц и 35 часов менеджера',
      items=[('Экономия стекла, берём только половину', '510 000'), ('Повторные заказы после напоминаний', '41 000'),
             ('Продажа ненужных остатков', '32 500')],
      foot='Внедрение 350 000 тг · окупается за 19 дней · в осторожном расчёте за полтора месяца · платежей нет',
      n=('Мы записали себе только половину экономии стекла: это осторожный расчёт.', 'Что это даёт KSM в деньгах.',
         ['580 тысяч в месяц и 35 часов менеджера.', 'Стекло: миллион, берём половину, часть кусков менеджеры нашли бы сами.',
          'Окупаемость 19 дней, платежей нет, интернет не нужен.', 'На экране: слайд 7.'], 'И это уже рабочее место.')),
 dict(p='paper', kind='steps', who='Третий', h='Это уже рабочее место менеджера', sub='Не пять файлов, а программа, в которой можно работать завтра.',
      items=[('Клиент', 'Заявка', 'Из мессенджера или от менеджера'), ('Сразу', 'Сделка', 'Сама встаёт на этап «Новая»'),
             ('Сегодня', 'Задача', 'В календаре и в напоминаниях'), ('Руководитель', 'Отчёт', 'По менеджерам и видам товара')],
      n=('Третье отличие: программа закрывает весь путь заявки, а не только расчёт.', 'И это уже рабочее место.',
         ['Заявка сама становится сделкой и задачей.', 'Руководитель видит отчёт.',
          'Мессенджеры говорить честно: «подготовлены, включаются вводом токена, проверены на имитации».'], 'Первая неделя.')),
 dict(p='paper', kind='steps', who='Третий', h='Первая неделя: склад, правило, прайс', sub='Со второй недели программа уже экономит стекло.',
      items=[('День 1–2', 'Склад в программу', 'Перепишем все куски со стеллажей'), ('День 3', 'Правило после резки', 'Менеджер добавляет новый кусок'),
             ('День 4–5', 'Настоящий прайс', 'Заменим учебные цены ценами KSM')],
      n=('Начать можно без программиста и без покупки оборудования.', 'Что мы сделаем в первую неделю.',
         ['Переписать куски.', 'Правило: после резки добавить новый кусок.', 'Заменить учебный прайс настоящим.'], 'Итог.')),
 dict(p='navy', kind='close', who='Третий', h='Одна программа.<br>Без ежемесячных платежей.<br>Окупается за 19 дней.',
      foot='Triple Trouble · готовы показать программу и ответить на вопросы',
      n=('Последняя фраза, после неё пауза.', 'Спасибо.',
         ['Готовы показать программу и ответить на вопросы.',
          'На вопросы отвечает один: Первый про программу, Второй про расчёты и заказы, Третий про деньги.'], '')),
 # --- запасные слайды для ответов на вопросы
 dict(p='paper', kind='reasons', who='Второй, если спросят', label='Запасной слайд', h='Что не получилось и что дальше',
      items=[('61 %, а не 65 %', 'Остатков не хватает: зеркальных деталей на 46 м², а зеркальных остатков на 21 м². Дальше: более долгий перебор раскладок.'),
             ('Опечатки в названиях', 'В закрытом прогоне ассистент отдал бы такой вопрос менеджеру. Сейчас помощник на экране уже исправляет опечатки, без нейросети.'),
             ('Оценка напоминаний завышена', '0,80 получено на тех же данных, честная оценка 0,77. Дальше: проверка на заявках KSM.')],
      n=('Честный ответ: что не получилось и что с этим делать.', 'Раскрой дал 61 процент, а не 65.',
         ['Причина: под часть деталей на складе нет куска. Зеркал заказано на 46 м², а зеркальных остатков 21 м².',
          'Нейросеть тут не поможет: раскрой это перебор раскладок, а не текст.',
          'За 61,35 % по формуле кейса выходит 15 баллов из 20.'], '')),
 dict(p='paper', kind='reasons', who='Третий, если спросят', label='Запасной слайд', h='На чём стоит расчёт',
      items=[('Половина экономии стекла', 'Часть кусков менеджеры нашли бы и сами.'), ('30 % лишних остатков продаётся за месяц', 'Наше допущение.'),
             ('Каждое десятое напоминание даёт заказ', 'Наше допущение. KSM может подставить свои числа.')],
      n=('Допущения названы прямо, KSM может их поменять.', 'Миллион на раскрое считает программа организаторов.',
         ['Остальное наши допущения.', 'Расчёт сделан на открытых данных одного месяца.'], '')),
 dict(p='paper', kind='reasons', who='Первый, если спросят', label='Запасной слайд', h='Что сделали сами и что ещё есть',
      items=[('Готовых моделей в программе нет', 'Python без сторонних библиотек, второй расчёт на Rust. Код писали с помощью ИИ-ассистента Claude.'),
             ('Мессенджеры подготовлены', 'Telegram, WhatsApp и Instagram включаются вводом токена. Проверено на имитации, без настоящих аккаунтов.'),
             ('Заказы, отчёты, склад', 'Расчёт заказа по правилам KSM, продажи по менеджерам, остатки с фильтрами и поиском.')],
      n=('Отвечать прямо: что сделано, а что только подготовлено.', 'Готовых моделей в программе нет.',
         ['Мессенджеры: говорить «подготовлены, проверены на имитации».'], '')),
]

PAL = {'navy': ('#071220', '#eef4fc', '#a9bfdc', '#1e3252'), 'paper': ('#f5f7fa', '#0c1726', '#55647a', '#d5dde8'),
       'blue': ('#0864bd', '#ffffff', '#deebfb', '#3d86cf')}


def body(s):
    e = html.escape
    k = s['kind']
    lab = f'<p class="label">{e(s["label"])}</p>' if s.get('label') else ''
    foot = f'<p class="foot">{e(s["foot"])}</p>' if s.get('foot') else ''
    sub = f'<p class="sub">{e(s["sub"])}</p>' if s.get('sub') else ''
    if k == 'title':
        return f'<div class="mark">KSM</div><h1>{e(s["h"])}</h1>{sub}<div class="grow"></div>{foot}'
    if k == 'statement':
        return f'{lab}<div class="grow"></div><h1>{e(s["h"])}</h1>{sub}<div class="grow"></div>'
    if k == 'big':
        return f'{lab}<div class="grow"></div><p class="num">{e(s["h"])}</p>{sub}<div class="grow"></div>{foot}'
    if k == 'close':
        return f'<div class="grow"></div><h1 class="closing">{s["h"]}</h1><div class="grow"></div>{foot}'
    if k == 'steps':
        cells = ''.join(f'<div><p class="no">{e(n)}</p><h3>{e(t)}</h3><p>{e(d)}</p></div>' for n, t, d in s['items'])
        return f'{lab}<h2>{e(s["h"])}</h2>{sub}<div class="grow"></div><div class="steps c{len(s["items"])}">{cells}</div><div class="grow"></div>'
    if k == 'reasons':
        rows = ''.join(f'<div><h3>{e(t)}</h3><p>{e(d)}</p></div>' for t, d in s['items'])
        return f'{lab}<h2>{e(s["h"])}</h2><div class="grow"></div><div class="reasons">{rows}</div><div class="grow"></div>'
    if k == 'data':
        cells = ''.join(f'<div><p class="v">{e(v)}</p><p>{e(d)}</p></div>' for v, d in s['items'])
        return f'{lab}<h2>{e(s["h"])}</h2><div class="grow"></div><div class="data">{cells}</div><div class="grow"></div>{foot}'
    if k == 'money':
        rows = ''.join(f'<div><p>{e(t)}</p><p class="v">{e(v)} тг</p></div>' for t, v in s['items'])
        return f'{lab}<h2>{e(s["h"])}</h2><div class="grow"></div><div class="money">{rows}</div><div class="grow"></div>{foot}'
    raise ValueError(k)


def fonts_css():
    out = []
    for w in (500, 600, 800):
        for sub, rng in (('cyrillic', 'U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116'), ('latin', 'U+0000-00FF,U+2000-206F,U+20AC,U+2212')):
            p = os.path.join(FONTS, f'manrope-{sub}-{w}-normal.woff2')
            if os.path.exists(p):
                b = base64.b64encode(open(p, 'rb').read()).decode()
                out.append(f"@font-face{{font-family:'Manrope';font-weight:{w};src:url(data:font/woff2;base64,{b}) format('woff2');unicode-range:{rng}}}")
    return '\n'.join(out)


CSS = '''
*{box-sizing:border-box}html,body{margin:0;height:100%;background:#000;overflow:hidden}
body{font-family:'Manrope',-apple-system,"Segoe UI",Arial,sans-serif}
.deck{position:fixed;left:50%;top:50%;width:1280px;height:720px;transform-origin:center;transform:translate(-50%,-50%) scale(var(--k,1))}
section{position:absolute;inset:0;display:none;flex-direction:column;padding:64px 80px 56px;background:var(--bg);color:var(--fg)}
section.on{display:flex}
h1,h2,h3,p{margin:0}
h1{font-size:76px;font-weight:600;line-height:.98;letter-spacing:-.03em;text-wrap:balance}
h2{font-size:54px;font-weight:600;line-height:1;letter-spacing:-.025em;text-wrap:balance;max-width:20ch}
h3{font-size:30px;font-weight:600;letter-spacing:-.01em;line-height:1.1}
p{font-size:26px;line-height:1.3;font-weight:500}
.sub{color:var(--soft);font-size:30px;margin-top:22px;max-width:30ch}
.label{font-size:18px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:var(--soft);margin-bottom:18px}
.foot{font-size:20px;color:var(--soft);border-top:2px solid var(--line);padding-top:16px}
.grow{flex:1}
.mark{font-size:22px;font-weight:800;letter-spacing:.18em;color:var(--soft);margin-bottom:auto}
section[data-k=title] h1{font-size:92px;margin-top:120px}
section[data-k=title] .sub{max-width:34ch}
.num{font-size:220px;font-weight:600;line-height:1;letter-spacing:-.05em;white-space:nowrap;margin-bottom:10px}
section[data-k=big] .sub{font-size:34px;max-width:26ch}
.closing{font-size:70px;line-height:1.08}
.steps{display:grid;gap:0;border-top:2px solid var(--line)}.steps.c4{grid-template-columns:repeat(4,1fr)}.steps.c3{grid-template-columns:repeat(3,1fr)}
.steps>div{padding:22px 26px 0 0;border-right:2px solid var(--line);margin-right:26px}.steps>div:last-child{border:0;margin:0}
.steps .no{font-size:20px;font-weight:600;color:var(--soft);letter-spacing:.06em;text-transform:uppercase;margin-bottom:10px}
.steps p{color:var(--soft);font-size:24px;margin-top:8px}
.reasons>div{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:36px;padding:22px 0;border-top:2px solid var(--line);align-items:baseline}
.reasons p{color:var(--soft);font-size:25px}
.data{display:grid;grid-template-columns:repeat(3,1fr);gap:40px}
.data .v{font-size:86px;font-weight:600;letter-spacing:-.04em;line-height:1;margin-bottom:12px}
.data p{color:var(--soft)}.data .v{color:var(--fg)}
.money>div{display:flex;justify-content:space-between;gap:30px;align-items:baseline;padding:20px 0;border-top:2px solid var(--line)}
.money p{font-size:30px}.money .v{font-size:40px;font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}
section[data-k=money] h2{max-width:none;font-size:60px}
.pg{position:absolute;right:80px;top:64px;font-size:18px;color:var(--soft);font-variant-numeric:tabular-nums}
#notes{position:fixed;left:0;right:0;bottom:0;max-height:42vh;overflow:auto;background:#101418;color:#e8edf2;font:500 17px/1.45 'Manrope',sans-serif;padding:14px 22px;display:none;z-index:5}
#notes.on{display:block}#notes b{color:#7cc4ff}#notes ul{margin:4px 0 6px 20px;padding:0}
@media print{@page{size:1280px 720px;margin:0}html,body{overflow:visible;height:auto;background:none}
.deck{position:static;transform:none;width:auto;height:auto}section{position:relative;display:flex!important;width:1280px;height:720px;break-after:page;inset:auto}#notes{display:none!important}}
'''
JS = '''
const S=[...document.querySelectorAll('section')],N=window.NOTES;let i=Math.max(0,Math.min(S.length-1,(+location.hash.slice(1)||1)-1));
function show(){S.forEach((s,k)=>s.classList.toggle('on',k===i));location.hash=i+1;const n=N[i];
document.getElementById('notes').innerHTML='<b>Слайд '+(i+1)+' из '+S.length+'. Говорит: '+n.who+'</b><br>Главное: '+n.key+'<br>Начать: '+n.open+'<ul>'+n.track.map(t=>'<li>'+t+'</li>').join('')+'</ul>'+(n.next?'Переход: '+n.next:'')}
function fit(){document.documentElement.style.setProperty('--k',Math.min(innerWidth/1280,innerHeight/720))}
addEventListener('resize',fit);fit();show();
addEventListener('keydown',e=>{if(['ArrowRight','PageDown',' ','Enter'].includes(e.key)){i=Math.min(S.length-1,i+1);show()}
else if(['ArrowLeft','PageUp','Backspace'].includes(e.key)){i=Math.max(0,i-1);show()}
else if(e.key==='Home'){i=0;show()}else if(e.key==='End'){i=S.length-1;show()}
else if(e.key.toLowerCase()==='n'||e.key.toLowerCase()==='т')document.getElementById('notes').classList.toggle('on')
else if(e.key.toLowerCase()==='f'||e.key.toLowerCase()==='а'){document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen()}});
addEventListener('click',e=>{if(e.target.closest('#notes'))return;i=e.clientX<innerWidth/3?Math.max(0,i-1):Math.min(S.length-1,i+1);show()});
'''


def build():
    import json
    secs, notes = [], []
    for k, s in enumerate(S):
        bg, fg, soft, line = PAL[s['p']]
        secs.append(f'<section data-k="{s["kind"]}" style="--bg:{bg};--fg:{fg};--soft:{soft};--line:{line}">{body(s)}<span class="pg">{k + 1}</span></section>')
        key, opn, track, nxt = s['n']
        notes.append({'who': s['who'], 'key': key, 'open': opn, 'track': track, 'next': nxt})
    page = ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Triple Trouble: защита, кейс KSM</title><style>'
            + fonts_css() + CSS + '</style></head><body><div class="deck">' + ''.join(secs) + '</div><div id="notes"></div><script>window.NOTES='
            + json.dumps(notes, ensure_ascii=False) + ';' + JS + '</script></body></html>')
    out = os.path.join(HERE, 'ksm-pitch.html')
    open(out, 'w', encoding='utf-8').write(page)
    # исходник в формате Marp: тот же текст и заметки
    md = ['---', 'marp: true', 'size: 16:9', 'paginate: true', '---', '']
    for k, s in enumerate(S):
        md.append(f'<!-- _class: {s["p"]} {s["kind"]} -->')
        if s.get('label'):
            md.append(f'_{s["label"]}_\n')
        md.append(('# ' if s['kind'] in ('title', 'statement', 'big', 'close') else '## ') + s['h'].replace('<br>', ' '))
        if s.get('sub'):
            md.append('\n' + s['sub'])
        for it in s.get('items', []):
            md.append('- ' + ': '.join(f'**{x}**' if j == 0 else x for j, x in enumerate(it)))
        if s.get('foot'):
            md.append('\n' + s['foot'])
        key, opn, track, nxt = s['n']
        md.append(f'\n<!--\nГоворит {s["who"]}. Главное, что должны запомнить: {key}\nНачать словами: {opn}\n' + '\n'.join('• ' + t for t in track) + (f'\nПереход: {nxt}' if nxt else '') + '\n-->')
        if k < len(S) - 1:
            md.append('\n---\n')
    open(os.path.join(HERE, 'ksm-pitch.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    for c in ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'):
        if os.path.exists(c):
            pdf = os.path.join(HERE, 'ksm-pitch.pdf')
            subprocess.run([c, '--headless', '--disable-gpu', '--no-pdf-header-footer', f'--print-to-pdf={pdf}', 'file://' + out],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
            print('PDF:', pdf)
            break
    print('HTML:', out, '| слайдов:', len(S))


if __name__ == '__main__':
    build()
