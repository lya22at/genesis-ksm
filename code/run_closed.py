#!/usr/bin/env python3
"""Полный прогон одной командой.

  python3 code/run_closed.py <папка с файлами набора> [папка результата]

В папке набора должны лежать файлы stock*.csv, orders*.csv, questions*.csv, applications*.csv,
dialogs*.csv (как их публикуют организаторы). Результат: solution.csv, sale_cards.csv,
answers.csv, picks.csv, verdicts.csv в папке closed_run.
Модель напоминаний всегда обучается на открытых заявках из code/data_open.
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(core.ROOT, 'closed_run')
    core.init()
    t = time.time()
    done = core.run_all(src, dst)
    print(f'готово за {time.time() - t:.0f} с, файлы в {dst}:', ', '.join(done))
