#!/usr/bin/env python3
"""Раскрой: выбор вычислительного ядра.

Основное ядро: новое, на Rust (исходники в engine/server, готовый файл в engine/bin), до 10 000 шагов.
Запасное ядро: прежнее, на Python (code/cutting.py). Оно нужно в трёх случаях:
  - на компьютере нет готового файла нового ядра (Windows, Linux, Mac на Intel) или система не дала его запустить;
  - новое ядро отклонило входные таблицы или завершилось с ошибкой;
  - проверка организаторов (validate.py) оценила результат запасного ядра выше.
Оба результата оцениваются одной и той же программой проверки организаторов, в файл идёт лучший;
при равенстве берётся новое ядро.

Режим задаётся переменной окружения KSM_ENGINE: best (по умолчанию), new (только новое, запасное лишь при сбое),
old (только прежнее).
"""
import csv, json, os, platform, re, subprocess, sys, tempfile, time

import cutting

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VALIDATE = os.path.join(HERE, 'data_open', 'validate.py')
NEW_STEPS = 10000      # предел шагов нового ядра
OLD_STEPS = 8000       # число шагов прежнего ядра (проверенное значение)
NEW_TIMEOUT = 180      # секунд на новое ядро
OLD_BUDGET = 420       # секунд на улучшение раскладки прежним ядром; после этого берётся то, что уже найдено
LAST = {}              # что произошло при последнем расчёте: показывается в журнале прогона


class _P:
    """Деталь на схеме: остальной программе нужен только её номер."""
    __slots__ = ('id',)

    def __init__(self, pid):
        self.id = pid


def binary():
    name = None
    if sys.platform == 'darwin' and platform.machine() == 'arm64':
        name = 'cutting-engine-macos-arm64'
    elif sys.platform.startswith('win'):
        name = 'cutting-engine-windows-x64.exe'
    elif sys.platform.startswith('linux'):
        name = 'cutting-engine-linux-x64'
    p = os.path.join(ROOT, 'engine', 'bin', name) if name else None
    return p if p and os.path.isfile(p) else None


def _write(path, rows):
    cols = []
    for r in rows:
        for k in r:
            if k is not None and k not in cols:
                cols.append(k)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def score(tmp, rows):
    """Оценка программой организаторов: (доля площади, число ошибок) или None, если проверить не удалось."""
    sol = os.path.join(tmp, 'check.csv')
    cutting.write_solution(rows, sol)
    try:
        out = subprocess.run([sys.executable, VALIDATE, os.path.join(tmp, 'stock.csv'), os.path.join(tmp, 'orders.csv'),
                              sol, os.path.join(tmp, 'materials.csv')], capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'coverage=([0-9.]+)\s+invalid=(\d+)', out)
    return (float(m.group(1)), int(m.group(2))) if m else None


def run_new(tmp, steps):
    """Новое ядро. Возвращает (rows, layouts) или строку с причиной, почему результата нет."""
    b = binary()
    if not b:
        return 'для этой системы нет готового файла нового ядра'
    sol = os.path.join(tmp, 'new.csv')
    try:
        r = subprocess.run([b, 'solve', os.path.join(tmp, 'stock.csv'), os.path.join(tmp, 'orders.csv'),
                            os.path.join(tmp, 'materials.csv'), sol, str(min(int(steps), NEW_STEPS))],
                           capture_output=True, text=True, timeout=NEW_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return f'новое ядро не запустилось: {e}'
    if r.returncode != 0:
        return 'новое ядро отказалось считать: ' + (r.stderr.strip()[:300] or f'код {r.returncode}')
    try:
        with open(sol, encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError) as e:
        return f'ответ нового ядра не прочитан: {e}'
    layouts = {}
    for lay in info.get('layouts', []):
        layouts[lay['remnant_id']] = [(_P(p['part_id']), p['x'], p['y'], p['width'], p['height'], p['rot']) for p in lay['parts']]
    return rows, layouts


def solve(stock, orders, mats, iters=None, log=None):
    """Возвращает (rows, layouts) в том же виде, что cutting.solve."""
    mode = os.environ.get('KSM_ENGINE', 'best').strip().lower()
    say = log or (lambda s: None)
    LAST.clear()
    old_steps = iters or OLD_STEPS
    if mode == 'old':
        LAST.update(engine='прежнее', note='выбрано настройкой KSM_ENGINE=old')
        return cutting.solve(stock, orders, mats, iters=old_steps, deadline=time.monotonic() + OLD_BUDGET)
    with tempfile.TemporaryDirectory(prefix='ksm-cut-') as tmp:
        _write(os.path.join(tmp, 'stock.csv'), stock)
        _write(os.path.join(tmp, 'orders.csv'), orders)
        _write(os.path.join(tmp, 'materials.csv'), mats)
        new = run_new(tmp, NEW_STEPS)
        new_score = None
        if isinstance(new, str):
            say('раскрой: ' + new + '; считает прежнее ядро')
            LAST['new'] = new
        else:
            new_score = score(tmp, new[0])
            LAST['new'] = new_score
            if new_score and new_score[1] > 0:
                say(f'раскрой: у нового ядра ошибок по проверке организаторов: {new_score[1]}')
        new_ok = new_score is not None and new_score[1] == 0
        if mode == 'new' and new_ok:
            LAST.update(engine='новое', note='выбрано настройкой KSM_ENGINE=new')
            return new
        old = cutting.solve(stock, orders, mats, iters=old_steps, deadline=time.monotonic() + OLD_BUDGET)
        old_score = score(tmp, old[0])
        LAST['old'] = old_score
    if new_ok and (old_score is None or old_score[1] > 0 or new_score[0] >= old_score[0]):
        LAST.update(engine='новое')
        say(f'раскрой: новое ядро {100 * new_score[0]:.2f} %, прежнее '
            + (f'{100 * old_score[0]:.2f} %' if old_score else 'не проверено') + '; в файл идёт новое')
        return new
    LAST.update(engine='прежнее')
    if new_ok:
        say(f'раскрой: новое ядро {100 * new_score[0]:.2f} %, прежнее {100 * old_score[0]:.2f} %; в файл идёт прежнее, оно закрыло больше')
    return old
