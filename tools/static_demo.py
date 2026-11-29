#!/usr/bin/env python3
"""Публичная демо-версия программы для GitHub Pages.

GitHub Pages показывает только готовые файлы и не запускает Python. Поэтому сборщик запускает программу
на открытых данных во временной папке, заранее сохраняет ответы сервера в файлы api/*.json, а страница
читает их вместо сервера. Изменения в демо-версии не сохраняются, помощник отвечает на подготовленные вопросы.
Закрытые данные в демо-версию не попадают.

Запуск: python3 tools/static_demo.py <папка, куда собрать сайт>
"""
import ast, csv, hashlib, json, os, re, shutil, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = 'Это демо-версия на открытых данных: изменения здесь не сохраняются. Полная версия запускается на ноутбуке двойным щелчком.'


def norm(route, body):
    """Одинаковая запись запроса в Python и в браузере: по ней ищется файл с ответом."""
    out = {}
    for k, v in (body or {}).items():
        if isinstance(v, str):
            t = v.strip()
            if route == '/api/ask' and k == 'q':
                t = re.sub(r'[\s?!.]+$', '', re.sub(r'\s+', ' ', t.lower().replace('ё', 'е')))
            elif re.fullmatch(r'-?\d+(\.\d+)?', t):
                f = float(t)
                t = int(f) if f.is_integer() else f
            v = t
        elif isinstance(v, float) and v.is_integer():
            v = int(v)
        out[k] = v
    return route + '|' + json.dumps(out, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def fnv(s):
    h = 0x811c9dc5
    for b in s.encode('utf-8'):
        h = ((h ^ b) * 0x01000193) & 0xffffffff
    return f'{h:08x}'


def main(dst):
    tmp = tempfile.mkdtemp(prefix='ksm-demo-')
    shutil.copytree(os.path.join(ROOT, 'code'), os.path.join(tmp, 'code'), ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy(os.path.join(ROOT, 'buyers_top50.csv'), tmp)
    sys.path.insert(0, os.path.join(tmp, 'code'))
    import app, core, channels, workcrm                       # noqa: E402  (модули из временной копии)
    core.init()
    app.compute_cut()
    for source, client, text in (('WhatsApp', 'Тестовая заявка: мебельная мастерская', 'Здравствуйте! Нужно зеркало 4 мм 600 на 400'),
                                 ('Telegram', 'Тестовая заявка: дизайн-студия', 'Сколько стоит стекло 6 мм прозрачное 1200х800?'),
                                 ('Instagram', 'Тестовая заявка: салон интерьера', 'Нужно калёное стекло 6 мм 1200 на 1200')):
        app.api_inbox_add({'source': source, 'client': client, 'text': text})

    out = {}

    def snap(route, body=None):
        res = app.ROUTES[route](body or {})
        if route == '/api/channels':                           # код входа и слово проверки в демо не показываем
            res = dict(res, pin='——', verify='——')
        out[fnv(norm(route, body or {}))] = res

    for r in ('/api/state', '/api/home', '/api/cut', '/api/stock', '/api/questions', '/api/dialogs', '/api/cards', '/api/managers',
              '/api/reminders', '/api/clients', '/api/crm', '/api/inbox', '/api/channels', '/api/orders'):
        snap(r)
    apps = core.load('applications')
    managers = sorted({a['manager'] for a in apps})
    board = workcrm.board()
    for d in (0, 30, 60, 90):
        for m in [''] + managers:
            snap('/api/reports', {'days': d, 'manager': m})
            for g in [''] + board['groups']:
                snap('/api/crm/board', {'manager': m, 'group': g, 'client': '', 'ctype': '', 'days': d})
    for t in board['types']:
        snap('/api/crm/board', {'manager': '', 'group': '', 'client': '', 'ctype': t, 'days': 0})
    for cid in sorted({a['client_id'] for a in apps}):
        snap('/api/client', {'id': cid})
    import orders                                             # noqa: E402
    olist = orders.all_orders()
    for o in olist:
        snap('/api/order', {'no': o['no']})
    for m in orders.materials():
        for edge in (True, False):
            for cut in (0, 1):
                snap('/api/order/calc', {'id': m['id'], 'height': 1316, 'width': 1124, 'pieces': 4, 'cutouts': cut, 'edge': edge})
    for mat in core.load('materials'):
        for l, w in ((500, 500), (2000, 1500), (1200, 1200), (600, 400), (1000, 1000)):
            for p in (False, True):
                snap('/api/query', {'material_id': mat['material_id'], 'length': l, 'width': w, 'premium': p})

    html = open(os.path.join(ROOT, 'code', 'index.html'), encoding='utf-8').read()
    qs = set(re.findall(r'class="ex">([^<]+)<', html)) | set(re.findall(r"'ask:([^']+)'", html))
    qs |= {r['question'] for r in csv.DictReader(open(os.path.join(ROOT, 'code', 'data_open', 'questions_open.csv'), encoding='utf-8-sig'))}
    tree = ast.parse(open(os.path.join(ROOT, 'code', 'test_assistant.py'), encoding='utf-8').read())
    qs |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
           and re.search(r'[а-яА-Я]', n.value) and ' ' in n.value and len(n.value) < 200}
    qs |= {'Сколько стоит зеркло 4 мм?', 'почём стекло прозрачое 6 мм', 'сколько стоит мателюкc 800 на 1600',
           'Сколько стоит зеркало 4 мм 500 на 500?', 'Сколько стоит стекло 6 мм прозрачное 1200х800?'}
    for o in olist:
        qs |= {f'сколько стоит заказ №{o["no"]}', f'сколько стоит заказ {o["no"]}', f'сколько стоит заказ № {o["no"]}'}
        for ln in o['lines']:
            qs |= {f'какое количество стекла в позиции {ln["line"]} заказа {o["no"]}', f'сколько стекла в позиции {ln["line"]} заказа {o["no"]}'}
    for q in qs:
        snap('/api/ask', {'q': q})

    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(os.path.join(dst, 'api'))
    for k, v in out.items():
        with open(os.path.join(dst, 'api', k + '.json'), 'w', encoding='utf-8') as f:
            json.dump(v, f, ensure_ascii=False, separators=(',', ':'), default=list)
    shutil.copytree(os.path.join(ROOT, 'code', 'fonts'), os.path.join(dst, 'fonts'))
    os.makedirs(os.path.join(dst, 'download'))
    for n in ('solution.csv', 'sale_cards.csv'):
        p = os.path.join(core.OUT, n)
        if os.path.exists(p):
            shutil.copy(p, os.path.join(dst, 'download', n))

    shim = '''<style>#demo-bar{position:fixed;left:248px;bottom:14px;z-index:50;max-width:360px;background:#071220;color:#e4ecf7;font-size:12.5px;line-height:1.4;padding:9px 13px;border-radius:12px;box-shadow:0 6px 20px rgba(0,0,0,.25)}
@media(max-width:760px){#demo-bar{left:8px;right:8px;top:8px;bottom:auto;max-width:none}}
#demo-bar b{color:#7cc4ff}#demo-toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:60;background:#071220;color:#fff;border-radius:12px;padding:12px 18px;max-width:min(560px,92vw);font-size:14px;box-shadow:0 10px 30px rgba(0,0,0,.3);display:none}</style>
<script>(function(){
const DEMO=__DEMO__;
const norm=(route,b)=>{const o={};Object.keys(b||{}).sort().forEach(k=>{let v=b[k];
 if(typeof v==='string'){let t=v.trim();if(route==='/api/ask'&&k==='q'){t=t.toLowerCase().replace(/ё/g,'е').replace(/\\s+/g,' ').replace(/[\\s?!.]+$/,'')}
 else if(/^-?\\d+(\\.\\d+)?$/.test(t)){t=Number(t)}v=t}o[k]=v});return route+'|'+JSON.stringify(o)};
const fnv=s=>{let h=0x811c9dc5;for(const b of new TextEncoder().encode(s)){h^=b;h=Math.imul(h,0x01000193)>>>0}return h.toString(16).padStart(8,'0')};
const toast=t=>{const e=document.getElementById('demo-toast');if(!e)return;e.textContent=t;e.style.display='block';clearTimeout(e._t);e._t=setTimeout(()=>e.style.display='none',4500)};
const ok=o=>new Response(JSON.stringify(o),{status:200,headers:{'Content-Type':'application/json'}});
const real=window.fetch.bind(window);
window.fetch=async(url,opt)=>{const u=String(url);if(!u.startsWith('/api/'))return real(url,opt);
 const route=u.split('?')[0];let body={};try{body=opt&&typeof opt.body==='string'?JSON.parse(opt.body):{}}catch(e){}
 const r=await real('api/'+fnv(norm(route,body))+'.json');if(r.ok)return r;
 if(route==='/api/ask')return ok({answer:'В демо-версии помощник отвечает только на подготовленные вопросы: цены из прайса, примеры со страницы «Ассистент по каталогу» и заказы из образцов, например «сколько стоит заказ №14705». Полная версия отвечает на любой вопрос.',kind:''});
 if(route==='/api/query'||route==='/api/order/calc'){toast('В демо-версии посчитаны примеры: размеры 500×500, 600×400, 1000×1000, 1200×1200 и 2000×1500. Полная версия считает любой размер.');return ok({error:'В демо-версии посчитаны только примеры размеров.'})}
 if(route==='/api/inbox/add'&&body.source==='Вручную')return ok({item:{}});
 toast(DEMO);return ok({error:DEMO})};
document.addEventListener('DOMContentLoaded',()=>{const b=document.createElement('div');b.id='demo-bar';
 b.innerHTML='<b>Демо-версия</b> на открытых данных кейса: изменения не сохраняются, заявки во входящих тестовые. Полная версия работает без интернета на ноутбуке.';
 document.body.prepend(b);const t=document.createElement('div');t.id='demo-toast';document.body.appendChild(t)});
})();</script>
'''.replace('__DEMO__', json.dumps(DEMO, ensure_ascii=False))
    page = html.replace('url(/fonts/', 'url(fonts/').replace('href="/download/', 'href="download/')
    i = page.index('<script>')
    page = page[:i] + shim + page[i:]
    # в сданной версии пропала строка, включающая ссылки-примеры под формой «Проверить заявку»; в демо она возвращена
    fix = ("<script>document.querySelectorAll('.qex').forEach(a=>a.onclick=e=>{e.preventDefault();"
           "$('q-mat').value=a.dataset.m;$('q-l').value=a.dataset.l;$('q-w').value=a.dataset.w;$('q-prem').checked=false;$('q-go').click()});</script>")
    j = page.rindex('</body>') if '</body>' in page else len(page)
    page = page[:j] + fix + page[j:]
    page = page.replace('<title>KSM: остатки, цены, клиенты</title>', '<title>KSM: остатки, цены, клиенты · демо Triple Trouble</title>')
    open(os.path.join(dst, 'index.html'), 'w', encoding='utf-8').write(page)
    open(os.path.join(dst, '.nojekyll'), 'w').close()
    shutil.rmtree(tmp, ignore_errors=True)
    size = sum(os.path.getsize(os.path.join(a, f)) for a, _, fs in os.walk(dst) for f in fs)
    print(f'готово: {len(out)} ответов, {size / 1e6:.1f} МБ, папка {dst}')


if __name__ == '__main__':
    main(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'site'))
