#!/usr/bin/env python3
"""Точный раскрой: какая деталь из какого остатка, с доказательством оптимальности.

Отдельная программа. В обычный запуск продукта не входит и на файлы закрытого прогона не влияет.
Нужна библиотека SciPy (математическое ядро HiGHS): python3 -m pip install scipy.

Запуск:
  python3 engine/exact/exact_cut.py stock.csv orders.csv materials.csv solution.csv [секунд на материал]

Метод (логическое разложение Бендерса, как в работах по точной двумерной упаковке):
  1. Главная задача (целочисленное программирование): каждой детали назначается не больше одного остатка.
     Учтены площадь остатка и все пары деталей, которые вдвоём в остаток не помещаются. Цель: максимум площади.
  2. Проверка: для каждого остатка с тремя и более деталями строго проверяется, что набор укладывается
     (гильотинный перебор, а если он не нашёл раскладку, целочисленная модель упаковки).
  3. Если набор не укладывается, находится его минимальная неукладываемая часть и запрещается для этого
     остатка и всех остатков не больше его. Главная задача решается снова.
  4. Когда все наборы укладываются, решение оптимально: главная задача была ослаблением настоящей.
Правила те же, что в программе проверки организаторов: отступ 5 мм, рез 3 мм, калёное стекло не режется.
"""
import csv, itertools, sys, time

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_array

TRIM, GAP, TOL = 5, 3, 2


def rd(p):
    with open(p, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


# ---------- укладка набора деталей в один остаток ----------

def pair_fits(a, b, W, H):
    """Две детали (с припуском на рез) в остатке W×H: точное условие, две детали всегда разделяются одной линией."""
    for aw, ah in (a, a[::-1]):
        for bw, bh in (b, b[::-1]):
            if (aw + bw <= W and max(ah, bh) <= H) or (ah + bh <= H and max(aw, bw) <= W):
                return True
    return False


def guillotine(items, W, H):
    """Гильотинная раскладка набора в W×H. Возвращает дерево раскладки или None.

    Для трёх и менее деталей это точная проверка: любая их раскладка гильотинная.
    """
    n = len(items)
    best = {}
    for i, (w, h) in enumerate(items):
        opts = []
        if w <= W and h <= H:
            opts.append((w, h, ('leaf', i, 0)))
        if (h, w) != (w, h) and h <= W and w <= H:
            opts.append((h, w, ('leaf', i, 1)))
        best[1 << i] = opts
    full = (1 << n) - 1
    for mask in range(1, full + 1):
        if mask & (mask - 1) == 0:
            continue
        cand = []
        sub = (mask - 1) & mask
        while sub:
            other = mask ^ sub
            if sub < other:
                for (w1, h1, t1) in best.get(sub, ()):
                    for (w2, h2, t2) in best.get(other, ()):
                        if w1 + w2 <= W and max(h1, h2) <= H:
                            cand.append((w1 + w2, max(h1, h2), ('H', t1, t2, w1)))
                        if h1 + h2 <= H and max(w1, w2) <= W:
                            cand.append((max(w1, w2), h1 + h2, ('V', t1, t2, h1)))
            sub = (sub - 1) & mask
        cand.sort(key=lambda c: (c[0], c[1]))
        pareto, lowest = [], 10 ** 9
        for c in cand:                      # оставляем только раскладки, которые не хуже по обеим сторонам
            if c[1] < lowest:
                pareto.append(c)
                lowest = c[1]
        best[mask] = pareto[:12]
    return best[full][0][2] if best.get(full) else None


def tree_coords(tree, x, y, out):
    if tree[0] == 'leaf':
        out[tree[1]] = (x, y, tree[2])
    elif tree[0] == 'H':
        tree_coords(tree[1], x, y, out)
        tree_coords(tree[2], x + tree[3], y, out)
    else:
        tree_coords(tree[1], x, y, out)
        tree_coords(tree[2], x, y + tree[3], out)


def exact_pack(items, W, H, limit=20):
    """Точная проверка укладки целочисленной моделью: координаты, поворот и взаимное положение каждой пары."""
    n = len(items)
    pairs = list(itertools.combinations(range(n), 2))
    nv = 3 * n + 4 * len(pairs)                 # x, y, поворот; для пары: слева, справа, ниже, выше
    X, Y, R = (lambda i: i), (lambda i: n + i), (lambda i: 2 * n + i)
    rows, cols, vals, lo, hi = [], [], [], [], []

    def add(terms, lb, ub):
        r = len(lo)
        for c, v in terms:
            rows.append(r); cols.append(c); vals.append(v)
        lo.append(lb); hi.append(ub)

    M = W + H
    for i, (w, h) in enumerate(items):
        add([(X(i), 1), (R(i), h - w)], -np.inf, W - w)      # x + ширина <= W
        add([(Y(i), 1), (R(i), w - h)], -np.inf, H - h)      # y + высота <= H
    for k, (i, j) in enumerate(pairs):
        b = 3 * n + 4 * k
        (wi, hi_), (wj, hj) = items[i], items[j]
        add([(X(i), 1), (R(i), hi_ - wi), (X(j), -1), (b, M)], -np.inf, M - wi)        # i слева от j
        add([(X(j), 1), (R(j), hj - wj), (X(i), -1), (b + 1, M)], -np.inf, M - wj)     # j слева от i
        add([(Y(i), 1), (R(i), wi - hi_), (Y(j), -1), (b + 2, M)], -np.inf, M - hi_)   # i ниже j
        add([(Y(j), 1), (R(j), wj - hj), (Y(i), -1), (b + 3, M)], -np.inf, M - hj)     # j ниже i
        add([(b, 1), (b + 1, 1), (b + 2, 1), (b + 3, 1)], 1, np.inf)
    A = coo_array((vals, (rows, cols)), shape=(len(lo), nv)).tocsr()
    ub = np.array([W] * n + [H] * n + [1] * (n + 4 * len(pairs)), dtype=float)
    res = milp(np.zeros(nv), constraints=LinearConstraint(A, lo, hi), integrality=np.ones(nv),
               bounds=Bounds(np.zeros(nv), ub), options={'time_limit': limit})
    if res.status == 0 and res.x is not None:
        return {i: (int(round(res.x[X(i)])), int(round(res.x[Y(i)])), int(round(res.x[R(i)]))) for i in range(n)}
    return None if res.status == 2 else 'unknown'      # 2: доказано, что укладки нет


CACHE = {}


def pack(items, W, H):
    """Укладка набора (детали уже с припуском на рез). Возвращает координаты, None (точно не укладывается) или 'unknown'."""
    key = (W, H, tuple(sorted(items)))
    if key not in CACHE:
        order = sorted(range(len(items)), key=lambda i: items[i])
        its = [items[i] for i in order]
        if sum(w * h for w, h in its) > W * H:
            res = None
        elif len(its) == 1:
            w, h = its[0]
            res = {0: (0, 0, 0)} if w <= W and h <= H else ({0: (0, 0, 1)} if h <= W and w <= H else None)
        else:
            tree = guillotine(its, W, H) if len(its) <= 9 else None
            if tree:
                res = {}
                tree_coords(tree, 0, 0, res)
            elif len(its) <= 3:
                res = None
            else:
                res = exact_pack(its, W, H)
        CACHE[key] = (res, None)
    res = CACHE[key][0]
    if not isinstance(res, dict):
        return res
    order = sorted(range(len(items)), key=lambda i: items[i])
    return {order[k]: v for k, v in res.items()}


# ---------- один материал ----------

def solve_material(parts, rems, budget, log):
    """parts: [(id, длина, ширина, премиум)], rems: [(id, длина, ширина, дефект)]. Возвращает (раскладка, верхняя граница, доказано)."""
    area = [p[1] * p[2] for p in parts]
    infl = [(p[1] + GAP, p[2] + GAP) for p in parts]
    box = [(r[1] - 2 * TRIM + GAP, r[2] - 2 * TRIM + GAP) for r in rems]
    var, cand = {}, [[] for _ in rems]
    for j, (W, H) in enumerate(box):
        for i, (w, h) in enumerate(infl):
            if parts[i][3] and rems[j][3]:
                continue
            if (w <= W and h <= H) or (h <= W and w <= H):
                var[i, j] = len(var)
                cand[j].append(i)
    if not var:
        return {}, 0, True
    nv = len(var)
    rows, cols, vals, lo, hi = [], [], [], [], []

    def add(terms, ub):
        r = len(hi)
        for c, v in terms:
            rows.append(r); cols.append(c); vals.append(v)
        lo.append(-np.inf); hi.append(ub)

    for i in range(len(parts)):                                   # деталь не больше чем в одном остатке
        t = [(var[i, j], 1) for j in range(len(rems)) if (i, j) in var]
        if len(t) > 1:
            add(t, 1)
    for j, (W, H) in enumerate(box):                              # площадь остатка
        add([(var[i, j], infl[i][0] * infl[i][1]) for i in cand[j]], W * H)
        for a, b in itertools.combinations(cand[j], 2):           # пары, которые вдвоём не помещаются
            if not pair_fits(infl[a], infl[b], W, H):
                add([(var[a, j], 1), (var[b, j], 1)], 1)
    c = np.zeros(nv)
    for (i, j), k in var.items():
        c[k] = -area[i]
    t0, it, bound, proven, uncertain = time.time(), 0, None, False, False
    best_sol, best_area = {}, -1
    while True:
        it += 1
        left = budget - (time.time() - t0)
        if left <= 1:
            break
        A = coo_array((vals, (rows, cols)), shape=(len(hi), nv)).tocsr()
        res = milp(c, constraints=LinearConstraint(A, lo, hi), integrality=np.ones(nv), bounds=Bounds(0, 1),
                   options={'time_limit': left, 'mip_rel_gap': 0.0})
        if res.x is None:
            break
        ub = -res.fun if res.status == 0 else (-res.mip_dual_bound if getattr(res, 'mip_dual_bound', None) is not None else None)
        if ub is not None:                                         # главная задача ослабленная: её оптимум это верхняя граница
            bound = ub if bound is None else min(bound, ub)
        assign = [[] for _ in rems]
        for (i, j), k in var.items():
            if res.x[k] > 0.5:
                assign[j].append(i)
        sol, bad = {}, 0
        for j, S in enumerate(assign):
            if not S:
                continue
            got = pack([infl[i] for i in S], *box[j])
            if isinstance(got, dict):
                sol[j] = [(S[k], v) for k, v in got.items()]
                continue
            bad += 1
            if got == 'unknown':
                uncertain = True                                   # проверка не успела: запрет не доказан, оптимальность не заявляем
            keep = sorted(S, key=lambda i: -area[i])               # запасной вариант: убираем мелкие детали, пока не уложится
            while keep:
                g2 = pack([infl[i] for i in keep], *box[j])
                if isinstance(g2, dict):
                    sol[j] = [(keep[k], v) for k, v in g2.items()]
                    break
                keep = keep[:-1]
            core = list(S)                                         # минимальная неукладываемая часть набора
            if got is None:
                for i in list(core):
                    rest = [q for q in core if q != i]
                    if len(rest) >= 2 and pack([infl[q] for q in rest], *box[j]) is None:
                        core = rest
            W, H = box[j]
            for j2, (W2, H2) in enumerate(box):                    # запрет для этого остатка и всех не больше его
                if ((W2 <= W and H2 <= H) or (W2 <= H and H2 <= W)) and all((i, j2) in var for i in core):
                    add([(var[i, j2], 1) for i in core], len(core) - 1)
        log(f'    шаг {it}: площадь {(-res.fun) / 1e6:.3f} м², неукладываемых остатков {bad}, ограничений {len(hi)}, {time.time() - t0:.0f} с')
        got_area = sum(area[i] for items in sol.values() for i, _ in items)
        if got_area > best_area:
            best_sol, best_area = sol, got_area
        if bad == 0:
            proven = res.status == 0 and not uncertain
            break
    return best_sol, bound, proven


def repair(sol_assign, infl, box):
    """Если время вышло: из неукладываемых наборов убираем самые мелкие детали, пока набор не уложится."""
    out = {}
    for j, S in sol_assign.items():
        S = sorted(S, key=lambda i: -infl[i][0] * infl[i][1])
        while S:
            got = pack([infl[i] for i in S], *box[j])
            if isinstance(got, dict):
                out[j] = [(S[k], v) for k, v in got.items()]
                break
            S = S[:-1]
    return out


def tempered(parts, rems):
    """Калёное стекло не режется: деталь ставится только в остаток того же размера ±2 мм. Точное паросочетание."""
    pairs = [(i, j) for i, p in enumerate(parts) for j, r in enumerate(rems)
             if not (p[3] and r[3]) and ((abs(p[1] - r[1]) <= TOL and abs(p[2] - r[2]) <= TOL) or (abs(p[1] - r[2]) <= TOL and abs(p[2] - r[1]) <= TOL))]
    if not pairs:
        return {}
    rows, cols = [], []
    for k, (i, j) in enumerate(pairs):
        rows += [i, len(parts) + j]; cols += [k, k]
    A = coo_array((np.ones(len(rows)), (rows, cols)), shape=(len(parts) + len(rems), len(pairs))).tocsr()
    res = milp(np.array([-parts[i][1] * parts[i][2] for i, _ in pairs], dtype=float), constraints=LinearConstraint(A, -np.inf, 1),
               integrality=np.ones(len(pairs)), bounds=Bounds(0, 1))
    return {j: i for k, (i, j) in enumerate(pairs) if res.x[k] > 0.5}


def main():
    if len(sys.argv) < 5:
        print(__doc__); sys.exit(1)
    stock, orders, mats = rd(sys.argv[1]), rd(sys.argv[2]), rd(sys.argv[3])
    budget = float(sys.argv[5]) if len(sys.argv) > 5 else 600
    M = {m['material_id']: m for m in mats}
    rows = {o['part_id']: ('NEW', '', '', '') for o in orders}
    total = sum(int(o['длина_мм']) * int(o['ширина_мм']) for o in orders)
    covered = ub_all = 0
    all_proven = True
    for mid in sorted({o['material_id'] for o in orders}):
        P = [(o['part_id'], int(o['длина_мм']), int(o['ширина_мм']), o.get('премиум') == '1') for o in orders if o['material_id'] == mid]
        R = [(s['remnant_id'], int(s['длина_мм']), int(s['ширина_мм']), s.get('дефект') == '1') for s in stock if s['material_id'] == mid]
        name = M[mid]['название'] if mid in M else mid
        t0 = time.time()
        if mid in M and M[mid].get('закалённое') == '1':
            got = tempered(P, R)
            a = 0
            for j, i in got.items():
                rows[P[i][0]] = (R[j][0], 0, 0, 0)
                a += P[i][1] * P[i][2]
            covered += a; ub_all += a
            print(f'{name}: {len(got)} из {len(P)} деталей, {a / 1e6:.2f} м², оптимально (калёное: точное сопоставление)', flush=True)
            continue
        print(f'{name}: деталей {len(P)}, остатков {len(R)}', flush=True)
        sol, bound, proven = solve_material(P, R, budget, lambda s: print(s, flush=True))
        a = 0
        for j, items in sol.items():
            for i, (x, y, rot) in items:
                rows[P[i][0]] = (R[j][0], x + TRIM, y + TRIM, rot)
                a += P[i][1] * P[i][2]
        covered += a
        ub_all += bound if bound is not None else a
        all_proven &= proven
        print(f'  итог: {a / 1e6:.3f} м², верхняя граница {(bound or a) / 1e6:.3f} м², '
              f'{"ОПТИМАЛЬНО, доказано" if proven else "время вышло, оптимальность не доказана"}, {time.time() - t0:.0f} с', flush=True)
    with open(sys.argv[4], 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['part_id', 'remnant_id', 'x_mm', 'y_mm', 'rot'])
        for o in orders:
            w.writerow([o['part_id'], *rows[o['part_id']]])
    print(f'ВСЕГО: закрыто {100 * covered / total:.2f} %, верхняя граница {100 * ub_all / total:.2f} %, '
          f'{"оптимальность доказана для всех материалов" if all_proven else "не для всех материалов оптимальность доказана"}')


if __name__ == '__main__':
    main()
