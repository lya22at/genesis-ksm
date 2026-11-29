#!/usr/bin/env python3
"""Раскрой: подбор остатков под детали заказов.

Запуск: python3 cutting.py stock.csv orders.csv materials.csv solution.csv [итераций]
Только стандартная библиотека Python 3. Результат воспроизводим (фиксированное зерно).

Метод:
  1. Калёное стекло: резать нельзя, поэтому парное сопоставление деталь - остаток (размер ±2 мм).
  2. Остальные материалы: каждая деталь «раздувается» на ширину реза 3 мм, остаток уменьшается
     на отступ 5 мм, после чего укладка проверяется алгоритмом MaxRects.
  3. Для каждого остатка ищется набор деталей с максимальной площадью (перебор с отсечением),
     затем решение улучшается локальным поиском: несколько остатков освобождаются и
     заполняются заново, изменение принимается, если закрытая площадь не уменьшилась.
"""
import csv, sys, random, itertools, collections, time

TRIM, GAP, TOL = 5, 3, 2


def rd(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


# ---------- укладка прямоугольников (MaxRects) ----------

def _place(free, w, h, heur):
    best = None
    for (fx, fy, fw, fh) in free:
        for rot, (a, b) in enumerate(((w, h), (h, w))):
            if a <= fw and b <= fh:
                if heur == 0:
                    sc = (min(fw - a, fh - b), max(fw - a, fh - b))
                elif heur == 1:
                    sc = (fw * fh - a * b, min(fw - a, fh - b))
                elif heur == 2:
                    sc = (fy + b, fx)
                else:
                    sc = (fx + a, fy)
                if best is None or sc < best[0]:
                    best = (sc, fx, fy, a, b, rot)
            if w == h:
                break
    return best


def _split(free, x, y, w, h):
    out = []
    for (fx, fy, fw, fh) in free:
        if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
            out.append((fx, fy, fw, fh))
            continue
        if x > fx:
            out.append((fx, fy, x - fx, fh))
        if x + w < fx + fw:
            out.append((x + w, fy, fx + fw - x - w, fh))
        if y > fy:
            out.append((fx, fy, fw, y - fy))
        if y + h < fy + fh:
            out.append((fx, y + h, fw, fy + fh - y - h))
    res = []
    for i, a in enumerate(out):
        inside = False
        for j, b in enumerate(out):
            if i != j and a[0] >= b[0] and a[1] >= b[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]:
                if a != b or i > j:
                    inside = True
                    break
        if not inside:
            res.append(a)
    return res


def _try_order(BW, BH, items, order, heur):
    free = [(0, 0, BW, BH)]
    pos = [None] * len(items)
    for i in order:
        w, h = items[i]
        b = _place(free, w, h, heur)
        if b is None:
            return None
        _, x, y, a, bb, rot = b
        pos[i] = (x, y, rot)
        free = _split(free, x, y, a, bb)
    return pos


_cache = {}


def pack(BW, BH, items):
    """items: [(w,h)] уже с припуском на рез. Возвращает [(x,y,rot)] или None."""
    idx = sorted(range(len(items)), key=lambda i: items[i], reverse=True)
    canon = tuple(items[i] for i in idx)
    key = (BW, BH, canon)
    if key not in _cache:
        _cache[key] = _pack(BW, BH, canon)
    r = _cache[key]
    if r is None:
        return None
    out = [None] * len(items)
    for k, i in enumerate(idx):
        out[i] = r[k]
    return out


def _pack(BW, BH, items):
    n = len(items)
    if sum(w * h for w, h in items) > BW * BH:
        return None
    for w, h in items:
        if not ((w <= BW and h <= BH) or (h <= BW and w <= BH)):
            return None
    if n <= 4:
        orders = list(itertools.permutations(range(n)))
    else:
        keys = [lambda i: -items[i][0] * items[i][1], lambda i: -max(items[i]), lambda i: -min(items[i]),
                lambda i: -(items[i][0] + items[i][1]), lambda i: -items[i][0], lambda i: -items[i][1]]
        orders = [tuple(sorted(range(n), key=k)) for k in keys]
        rnd = random.Random(n * 7919 + BW)
        for _ in range(12):
            o = list(range(n))
            rnd.shuffle(o)
            orders.append(tuple(o))
    seen = set()
    for o in orders:
        sig = tuple(items[i] for i in o)
        if sig in seen:
            continue
        seen.add(sig)
        for heur in range(4):
            r = _try_order(BW, BH, items, o, heur)
            if r:
                return r
    return None


# ---------- модель ----------

class Bin:
    __slots__ = ('id', 'W', 'H', 'bw', 'bh', 'defect', 'cap', 'row')

    def __init__(self, row):
        self.row = row
        self.id = row['remnant_id']
        self.W, self.H = int(row['длина_мм']), int(row['ширина_мм'])
        self.bw, self.bh = self.W - 2 * TRIM + GAP, self.H - 2 * TRIM + GAP
        self.defect = row['дефект'] == '1'
        self.cap = max(0, self.bw) * max(0, self.bh)


class Part:
    __slots__ = ('id', 'l', 'w', 'area', 'prem', 'it', 'ia', 'row', 'n')

    def __init__(self, row, n=0):
        self.row = row
        self.n = n          # порядковый номер детали в файле заказов: по нему разрешаются равные случаи
        self.id = row['part_id']
        self.l, self.w = int(row['длина_мм']), int(row['ширина_мм'])
        self.area = self.l * self.w
        self.prem = row['премиум'] == '1'
        self.it = (self.l + GAP, self.w + GAP)
        self.ia = self.it[0] * self.it[1]


def fits_alone(b, p):
    if p.prem and b.defect:
        return False
    a, c = p.it
    return (a <= b.bw and c <= b.bh) or (c <= b.bw and a <= b.bh)


def best_subset(b, pool, node_limit=3000):
    """Набор деталей из pool с максимальной площадью, который укладывается в остаток b."""
    # Полный порядок: при равной площади решает размер, затем признак «без дефектов», затем номер в файле.
    # Без этого порядок равных деталей зависел бы от запуска, и они менялись бы местами внутри остатка.
    cands = sorted((p for p in pool if fits_alone(b, p)), key=lambda p: (-p.area, p.it, p.prem, p.n))
    n = len(cands)
    suf = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        suf[i] = suf[i + 1] + cands[i].area
    best = [0, []]
    nodes = [0]

    def dfs(i, chosen, area, ia):
        if area > best[0]:
            best[0], best[1] = area, chosen[:]
        if i >= n or nodes[0] > node_limit:
            return
        if area + min(suf[i], b.cap - ia) <= best[0]:
            return
        nodes[0] += 1
        p = cands[i]
        if ia + p.ia <= b.cap:
            chosen.append(p)
            if pack(b.bw, b.bh, [q.it for q in chosen]) is not None:
                dfs(i + 1, chosen, area + p.area, ia + p.ia)
            chosen.pop()
        # пропускаем детали того же размера: они дают тот же результат
        j = i + 1
        while j < n and cands[j].it == p.it and cands[j].prem == p.prem:
            j += 1
        dfs(j, chosen, area, ia)

    dfs(0, [], 0, 0)
    return best[0], best[1]


def solve_material(bins, parts, iters, rnd, deadline=None):
    assign = {b.id: [] for b in bins}
    pool = set(parts)
    for b in sorted(bins, key=lambda b: (b.cap, b.id)):
        _, ch = best_subset(b, pool)
        assign[b.id] = ch
        pool -= set(ch)
    if len(bins) < 2:
        return assign
    for it in range(iters):
        if deadline is not None and it % 20 == 0 and time.monotonic() > deadline:
            break       # время вышло: остаётся уже найденная раскладка, она верная
        k = rnd.choice((2, 2, 3, 3, 4))
        sel = rnd.sample(bins, min(k, len(bins)))
        old = {b.id: assign[b.id] for b in sel}
        old_area = sum(p.area for b in sel for p in old[b.id])
        loc = set(pool)
        for b in sel:
            loc |= set(old[b.id])
        rnd.shuffle(sel)
        if rnd.random() < 0.5:
            sel.sort(key=lambda b: (b.cap, b.id), reverse=rnd.random() < 0.5)
        new = {}
        new_area = 0
        for b in sel:
            a, ch = best_subset(b, loc, node_limit=1500)
            new[b.id] = ch
            new_area += a
            loc -= set(ch)
        if new_area >= old_area:
            for b in sel:
                assign[b.id] = new[b.id]
            pool = loc
    return assign


def solve_tempered(bins, parts):
    """Калёное: одна деталь на остаток, размеры совпадают ±2 мм. Паросочетание (алгоритм Куна)."""
    def ok(b, p):
        if p.prem and b.defect:
            return False
        return (abs(p.l - b.W) <= TOL and abs(p.w - b.H) <= TOL) or (abs(p.l - b.H) <= TOL and abs(p.w - b.W) <= TOL)
    adj = {p.id: [b for b in bins if ok(b, p)] for p in parts}
    match = {}

    def aug(p, seen):
        for b in adj[p.id]:
            if b.id in seen:
                continue
            seen.add(b.id)
            if b.id not in match or aug(match[b.id], seen):
                match[b.id] = p
                return True
        return False
    for p in sorted(parts, key=lambda p: -p.area):
        aug(p, set())
    return {b.id: ([match[b.id]] if b.id in match else []) for b in bins}


def solve(stock, orders, mats, iters=8000, seed=7, log=None, deadline=None):
    """Возвращает (rows, layouts). rows: строки solution.csv; layouts: {remnant_id: [(part,x,y,w,h,rot)]}"""
    M = {m['material_id']: m for m in mats}
    rnd = random.Random(seed)
    by_b, by_p = collections.defaultdict(list), collections.defaultdict(list)
    for s in stock:
        by_b[s['material_id']].append(Bin(s))
    for n, o in enumerate(orders):
        by_p[o['material_id']].append(Part(o, n))
    placed = {}
    layouts = {}
    for mat in sorted(by_p):
        bins, parts = by_b.get(mat, []), by_p[mat]
        tempered = M.get(mat, {}).get('закалённое') == '1'
        if tempered:
            assign = solve_tempered(bins, parts)
        else:
            n_it = max(200, int(iters * len(parts) / max(1, len(orders)) * 4))
            assign = solve_material(bins, parts, n_it, rnd, deadline)
        bd = {b.id: b for b in bins}
        for bid, ch in assign.items():
            if not ch:
                continue
            b = bd[bid]
            if tempered:
                p = ch[0]
                placed[p.id] = (bid, '', '', '')
                layouts[bid] = [(p, TRIM, TRIM, b.W - 2 * TRIM, b.H - 2 * TRIM, 0)]
                continue
            pos = pack(b.bw, b.bh, [p.it for p in ch])
            lay = []
            for p, (x, y, rot) in zip(ch, pos):
                w, h = (p.w, p.l) if rot else (p.l, p.w)
                placed[p.id] = (bid, x + TRIM, y + TRIM, rot)
                lay.append((p, x + TRIM, y + TRIM, w, h, rot))
            layouts[bid] = lay
        if log:
            tot = sum(p.area for p in parts)
            cov = sum(p.area for ch in assign.values() for p in ch)
            log(f'{mat}: деталей {len(parts)}, остатков {len(bins)}, закрыто {100 * cov / tot:.1f} % площади')
    rows = []
    for o in orders:
        pid = o['part_id']
        if pid in placed:
            bid, x, y, rot = placed[pid]
            rows.append({'part_id': pid, 'remnant_id': bid, 'x_mm': x, 'y_mm': y, 'rot': rot})
        else:
            rows.append({'part_id': pid, 'remnant_id': 'NEW', 'x_mm': '', 'y_mm': '', 'rot': ''})
    return rows, layouts


def find_remnants(stock, mats, material_id, length, width, premium=False, exclude=()):
    """Сквозной сценарий: остатки, из которых можно вырезать одну деталь. Лучший (с наименьшим отходом) первым."""
    M = {m['material_id']: m for m in mats}
    tempered = M.get(material_id, {}).get('закалённое') == '1'
    l, w = max(length, width), min(length, width)
    out = []
    for s in stock:
        if s['material_id'] != material_id or s['remnant_id'] in exclude:
            continue
        if premium and s['дефект'] == '1':
            continue
        W, H = int(s['длина_мм']), int(s['ширина_мм'])
        if tempered:
            good = (abs(l - W) <= TOL and abs(w - H) <= TOL) or (abs(l - H) <= TOL and abs(w - W) <= TOL)
            rot = 0
        else:
            a = l <= W - 2 * TRIM and w <= H - 2 * TRIM
            b = w <= W - 2 * TRIM and l <= H - 2 * TRIM
            good, rot = a or b, 0 if a else 1
        if good:
            out.append({'remnant': s, 'rot': rot, 'waste_mm2': W * H - l * w})
    out.sort(key=lambda r: r['waste_mm2'])
    return out


def write_solution(rows, path):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['part_id', 'remnant_id', 'x_mm', 'y_mm', 'rot'])
        w.writeheader()
        w.writerows(rows)


if __name__ == '__main__':
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(1)
    iters = int(sys.argv[5]) if len(sys.argv) > 5 else 8000
    rows, _ = solve(rd(sys.argv[1]), rd(sys.argv[2]), rd(sys.argv[3]), iters=iters, log=print)
    write_solution(rows, sys.argv[4])
    print('записано:', sys.argv[4])
