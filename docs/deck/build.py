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
THIRD = ('Без подгонки', 'На новых данных результат почти такой же, как на открытых.') if (CLOSE or not a) else \
        ('Те же правила', 'Результат другой, потому что в новых данных другие размеры деталей.')

# Каждый слайд: палитра, вид, кто говорит, заголовок, содержимое, заметки (главная мысль, с чего начать, тезисы, переход).
S = [
 dict(p='navy', kind='title', who='Первый', h='Деньги KSM лежат на стеллажах',
      sub='Программа для менеджера: находит остаток стекла, называет цену из прайса, подсказывает, кому напомнить.',
      foot='Команда Triple Trouble · GENESIS HACKATHON 2026 · кейс KSM КазСтеклоМонтаж',
      n=('Мы не ищем KSM новых клиентов, мы показываем деньги, которые уже лежат на складе.',
         'Мы команда Triple Trouble.', ['Назвать команду.', 'Одной фразой: что делает программа.'], 'Сначала о проблеме.')),
 dict(p='paper', kind='statement', who='Первый', h='После каждой резки остаётся кусок. Про него забывают',
      sub='Он лежит на стеллаже, а под новый заказ режут новый лист. Это лишние деньги каждый месяц.',
      n=('Проблема понятна без цифр: кусок есть, но его не находят.',
         'Когда режут стекло, остаются куски.', ['Куски лежат на складе, про них забывают.', 'Для нового заказа режут новый лист.'],
         'Мы сделали программу, которая находит этот кусок.')),
 dict(p='paper', kind='steps', who='Первый, кнопки нажимает Второй', h='Одна кнопка: остаток, цена, ответ, клиент',
      sub='Клиент просит зеркало 500 × 500 мм.',
      items=[('1', 'Склад', 'Есть кусок: стеллаж и ячейка'), ('2', 'Цена', 'По прайсу и сколько сэкономили'),
             ('3', 'Ответ', 'Готовая фраза клиенту'), ('4', 'Клиент', 'Кому ещё предложить')],
      n=('Менеджер делает одно действие и получает всё сразу.',
         'Покажем на примере: клиент просит зеркало 500 на 500.',
         ['Второй вводит размер и нажимает «Проверить».', 'Назвать четыре шага по экрану программы.',
          'Если программа не открылась: рассказать по слайду и не останавливаться.'], 'Насколько хорошо это работает?')),
 dict(p='navy', kind='big', who='Второй', label='Проверка организаторов на данных, которых мы не видели',
      h=f'{SHARE} %', sub='площади заказанных деталей вырезано из остатков, а не из нового стекла',
      foot=f'Ошибок в раскрое: {ERRS} · нового стекла не пришлось резать на {MONEY} тг',
      n=('Главное число защиты. Назвать его и сделать паузу.',
         'Организаторы проверили программу на данных, которых мы заранее не видели.',
         ['Назвать долю, число ошибок и сумму. (пауза)', 'Числа вписать после проверки в воскресенье.'],
         'Почему этому числу можно верить.')),
 dict(p='paper', kind='reasons', who='Второй', h='Этому числу можно верить',
      items=[('Считали не мы', 'Число выдала программа проверки организаторов.'),
             ('Два расчёта, один результат', 'Два независимых расчёта дали одинаковые 59 %.'), THIRD],
      n=('Три причины доверия, по одной фразе на каждую.', 'Почему этому числу можно верить.',
         ['Считала программа организаторов.', 'Мы сделали два расчёта независимо, оба дали 59 %.',
          'Третья причина зависит от результата: см. текст на слайде.', 'Не говорить «потолок» и «точный перебор».'],
         'И про цены.')),
 dict(p='blue', kind='data', who='Второй', h='Программа не придумывает цены',
      items=[('36 из 36', 'вопросов о ценах, ни одной выдуманной цены'), ('8 из 8', 'ответов менеджеров проверено верно'),
             ('77 %', 'клиентов из нашего списка заказывают снова. Наугад: 43 %')],
      foot='Цена берётся только из прайса. Если ответа нет, программа пишет «уточню у менеджера».',
      n=('В ассистенте нет нейросети, поэтому выдумать цену он не может.', 'И про цены.',
         ['Все проверочные вопросы без единой выдуманной цены.', 'Нет ответа в прайсе: «уточню у менеджера».'],
         'Что это даёт KSM в деньгах.')),
 dict(p='paper', kind='money', who='Третий', h='580 000 тг в месяц и 35 часов менеджера',
      items=[('Экономия стекла, берём только половину', '510 000'), ('Повторные заказы после напоминаний', '41 000'),
             ('Продажа ненужных остатков', '32 500')],
      foot='Внедрение 350 000 тг · окупается за 19 дней · в осторожном расчёте за полтора месяца · платежей нет',
      n=('Мы записали себе только половину экономии стекла: это осторожный расчёт.', 'Что это даёт KSM в деньгах.',
         ['580 тысяч в месяц и 35 часов менеджера.', 'Стекло: миллион, берём 510 тысяч, часть кусков менеджеры нашли бы сами.',
          'Ещё 74 тысячи: продажа остатков и напоминания.', 'Окупаемость 19 дней, платежей нет, интернет не нужен.'],
         'Что мы сделаем в первую неделю.')),
 dict(p='paper', kind='steps', who='Третий', h='Первая неделя: склад, правило, прайс', sub='Со второй недели программа уже экономит стекло.',
      items=[('День 1–2', 'Склад в программу', 'Перепишем все куски со стеллажей'), ('День 3', 'Правило после резки', 'Менеджер добавляет новый кусок'),
             ('День 4–5', 'Настоящий прайс', 'Заменим учебные цены ценами KSM')],
      n=('Начать можно без программиста и без покупки оборудования.', 'Что мы сделаем в первую неделю.',
         ['Переписать куски.', 'Правило: после резки добавить новый кусок.', 'Заменить учебный прайс настоящим.'], 'Итог.')),
 dict(p='navy', kind='close', who='Третий', h='Одна программа.<br>Без ежемесячных платежей.<br>Окупается за 19 дней.',
      foot='Triple Trouble · готовы показать программу и ответить на вопросы',
      n=('Последняя фраза, после неё пауза.', 'Спасибо.',
         ['Готовы показать программу и ответить на вопросы.', 'На вопросы отвечает один: Первый про программу, Второй про расчёты, Третий про деньги.'], '')),
 # --- запасные слайды для ответов на вопросы
 dict(p='paper', kind='reasons', who='Второй, если спросят', label='Запасной слайд', h='Что не получилось',
      items=[('59 %, а не 65 %', 'Остатков не хватает: зеркальных деталей на 52 м², а зеркальных остатков без дефектов на 29 м².'),
             ('Опечатки в названиях', 'Ассистент их не понимает и отдаёт такой вопрос менеджеру.'),
             ('Оценка напоминаний завышена', '0,80 получено на тех же данных, честная оценка 0,77.')],
      n=('Честный ответ на вопрос «что не получилось».', 'Раскрой не поднялся выше 59 процентов.', ['Назвать три пункта со слайда.'], '')),
 dict(p='paper', kind='reasons', who='Третий, если спросят', label='Запасной слайд', h='На чём стоит расчёт',
      items=[('Половина экономии стекла', 'Часть кусков менеджеры нашли бы и сами.'), ('30 % лишних остатков продаётся за месяц', 'Наше допущение.'),
             ('Каждое десятое напоминание даёт заказ', 'Наше допущение. KSM может подставить свои числа.')],
      n=('Допущения названы прямо, KSM может их поменять.', 'Миллион на раскрое считает программа организаторов.',
         ['Остальное наши допущения.', 'Даже при прибавке 59 против 50 процентов это около 157 тысяч в месяц.'], '')),
 dict(p='paper', kind='reasons', who='Первый, если спросят', label='Запасной слайд', h='Что сделали сами и что ещё есть',
      items=[('Готовых моделей в программе нет', 'Python без сторонних библиотек, второй расчёт на Rust. Код писали с помощью ИИ-ассистента Claude.'),
             ('Мессенджеры подготовлены', 'Telegram, WhatsApp и Instagram включаются вводом токена. Проверено на имитации, без настоящих аккаунтов.'),
             ('Отчёты и склад', 'Продажи по менеджерам и видам товара, остатки с фильтрами и поиском.')],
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
