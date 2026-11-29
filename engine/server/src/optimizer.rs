use rand::rngs::StdRng;
use rand::seq::SliceRandom;
use rand::{Rng, SeedableRng};
use serde::Serialize;
use std::cmp::Reverse;
use std::collections::{BTreeMap, HashMap, HashSet, VecDeque};

pub const TRIM: i64 = 5;
pub const GAP: i64 = 3;
pub const TOL: i64 = 2;

#[derive(Clone, Debug)]
pub struct Material {
    pub id: String,
    pub tempered: bool,
}

#[derive(Clone, Debug)]
pub struct Bin {
    pub id: String,
    pub material_id: String,
    pub width: i64,
    pub height: i64,
    pub defect: bool,
    pub tempered: bool,
}

impl Bin {
    fn inner_width(&self) -> i64 {
        self.width - 2 * TRIM + GAP
    }

    fn inner_height(&self) -> i64 {
        self.height - 2 * TRIM + GAP
    }

    fn cap(&self) -> i64 {
        self.inner_width().max(0) * self.inner_height().max(0)
    }
}

#[derive(Clone, Debug)]
pub struct Part {
    pub id: String,
    pub material_id: String,
    pub length: i64,
    pub width: i64,
    pub premium: bool,
}

impl Part {
    fn area(&self) -> i64 {
        self.length * self.width
    }

    fn inflated(&self) -> (i64, i64) {
        (self.length + GAP, self.width + GAP)
    }

    fn inflated_area(&self) -> i64 {
        let (w, h) = self.inflated();
        w * h
    }
}

#[derive(Clone, Copy, Debug)]
struct Placement {
    x: i64,
    y: i64,
    rot: usize,
}

#[derive(Serialize)]
pub struct SolutionRow {
    pub part_id: String,
    pub remnant_id: String,
    pub x_mm: Option<i64>,
    pub y_mm: Option<i64>,
    pub rot: Option<usize>,
    pub status: String,
}

#[derive(Serialize)]
pub struct LayoutPart {
    pub part_id: String,
    pub x: i64,
    pub y: i64,
    pub width: i64,
    pub height: i64,
    pub rot: usize,
}

#[derive(Serialize)]
pub struct Layout {
    pub remnant_id: String,
    pub material_id: String,
    pub width: i64,
    pub height: i64,
    pub defect: bool,
    pub tempered: bool,
    pub used_area: i64,
    pub parts: Vec<LayoutPart>,
}

#[derive(Serialize)]
pub struct Stats {
    pub total_parts: usize,
    pub placed_parts: usize,
    pub new_parts: usize,
    pub total_area: i64,
    pub placed_area: i64,
    pub coverage: f64,
    pub used_remnants: usize,
    pub iterations: usize,
}

pub struct SolveOutput {
    pub rows: Vec<SolutionRow>,
    pub layouts: Vec<Layout>,
    pub stats: Stats,
}

type PackKey = (i64, i64, Vec<(i64, i64)>);

pub struct Optimizer {
    cache: HashMap<PackKey, Option<Vec<Placement>>>,
    cache_limit: usize,
}

impl Optimizer {
    pub fn new() -> Self {
        Self {
            cache: HashMap::new(),
            cache_limit: 50_000,
        }
    }

    fn pack(&mut self, bw: i64, bh: i64, items: &[(i64, i64)]) -> Option<Vec<Placement>> {
        if items.is_empty() {
            return Some(Vec::new());
        }
        let mut indices: Vec<usize> = (0..items.len()).collect();
        indices.sort_by(|a, b| items[*b].cmp(&items[*a]));
        let canonical: Vec<(i64, i64)> = indices.iter().map(|i| items[*i]).collect();
        let key = (bw, bh, canonical.clone());
        // Раскладка в кэше хранится в каноническом порядке деталей. Её всегда нужно
        // переложить обратно в порядок запроса: раньше при попадании в кэш она возвращалась
        // как есть, координаты доставались не тем деталям, и детали накладывались друг на друга.
        let packed = match self.cache.get(&key) {
            Some(cached) => cached.clone(),
            None => {
                let fresh = pack_canonical(bw, bh, &canonical);
                if self.cache.len() < self.cache_limit {
                    self.cache.insert(key, fresh.clone());
                }
                fresh
            }
        };
        let packed = packed?;
        let mut output = vec![None; items.len()];
        for (canonical_index, original_index) in indices.into_iter().enumerate() {
            output[original_index] = Some(packed[canonical_index]);
        }
        output.into_iter().collect()
    }

    fn best_subset(
        &mut self,
        bin: &Bin,
        parts: &[Part],
        available: &[bool],
        node_limit: usize,
    ) -> (i64, Vec<usize>) {
        let mut candidates: Vec<usize> = (0..parts.len())
            .filter(|i| available[*i] && fits_alone(bin, &parts[*i]))
            .collect();
        candidates.sort_by(|a, b| {
            let pa = &parts[*a];
            let pb = &parts[*b];
            pa.area()
                .cmp(&pb.area())
                .reverse()
                .then_with(|| pa.inflated().cmp(&pb.inflated()))
                .then_with(|| pa.premium.cmp(&pb.premium))
                .then_with(|| pa.id.cmp(&pb.id))
        });
        let n = candidates.len();
        let mut suffix = vec![0_i64; n + 1];
        for i in (0..n).rev() {
            suffix[i] = suffix[i + 1] + parts[candidates[i]].area();
        }
        let mut best_area = 0_i64;
        let mut best = Vec::new();
        let mut chosen = Vec::new();
        let mut nodes = 0_usize;
        let mut tasks = vec![SearchTask::Enter(0, 0, 0)];

        while let Some(task) = tasks.pop() {
            match task {
                SearchTask::Enter(i, area, inflated_area) => {
                    if area > best_area {
                        best_area = area;
                        best = chosen.clone();
                    }
                    if i >= n || nodes >= node_limit {
                        continue;
                    }
                    if area + suffix[i].min(bin.cap() - inflated_area) <= best_area {
                        continue;
                    }
                    nodes += 1;
                    let part_index = candidates[i];
                    let part = &parts[part_index];
                    let mut next = i + 1;
                    while next < n {
                        let other = &parts[candidates[next]];
                        if other.inflated() != part.inflated() || other.premium != part.premium {
                            break;
                        }
                        next += 1;
                    }
                    if inflated_area + part.inflated_area() <= bin.cap() {
                        chosen.push(part_index);
                        let items: Vec<(i64, i64)> = chosen
                            .iter()
                            .map(|index| parts[*index].inflated())
                            .collect();
                        if self
                            .pack(bin.inner_width(), bin.inner_height(), &items)
                            .is_some()
                        {
                            tasks.push(SearchTask::AfterInclude(next, area, inflated_area));
                            tasks.push(SearchTask::Enter(
                                i + 1,
                                area + part.area(),
                                inflated_area + part.inflated_area(),
                            ));
                            continue;
                        }
                        chosen.pop();
                    }
                    tasks.push(SearchTask::Enter(next, area, inflated_area));
                }
                SearchTask::AfterInclude(next, area, inflated_area) => {
                    chosen.pop();
                    tasks.push(SearchTask::Enter(next, area, inflated_area));
                }
            }
        }
        (best_area, best)
    }

    pub fn solve(
        &mut self,
        bins: &[Bin],
        parts: &[Part],
        materials: &[Material],
        iterations: usize,
    ) -> Result<SolveOutput, String> {
        let material_map: HashMap<&str, &Material> = materials
            .iter()
            .map(|material| (material.id.as_str(), material))
            .collect();
        let mut bin_groups: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
        let mut part_groups: BTreeMap<&str, Vec<usize>> = BTreeMap::new();
        for (index, bin) in bins.iter().enumerate() {
            bin_groups.entry(&bin.material_id).or_default().push(index);
        }
        for (index, part) in parts.iter().enumerate() {
            part_groups
                .entry(&part.material_id)
                .or_default()
                .push(index);
        }

        let mut placements: HashMap<usize, (usize, Option<i64>, Option<i64>, Option<usize>)> =
            HashMap::new();
        let mut layouts = Vec::new();
        let mut random = StdRng::seed_from_u64(7);
        let mut executed_iterations = 0_usize;

        for (material_id, part_indices) in &part_groups {
            let empty = Vec::new();
            let bin_indices = bin_groups.get(material_id).unwrap_or(&empty);
            let tempered = material_map
                .get(material_id)
                .ok_or_else(|| format!("Неизвестный материал: {material_id}"))?
                .tempered;
            let assignment = if tempered {
                solve_tempered(bins, parts, bin_indices, part_indices)
            } else {
                let material_iterations = if iterations == 0 {
                    0
                } else {
                    (iterations * part_indices.len() / parts.len().max(1) * 4).max(200)
                };
                executed_iterations += material_iterations;
                self.solve_material(
                    bins,
                    parts,
                    bin_indices,
                    part_indices,
                    material_iterations,
                    &mut random,
                )?
            };

            for bin_index in bin_indices {
                let chosen = assignment.get(bin_index).cloned().unwrap_or_default();
                if chosen.is_empty() {
                    continue;
                }
                let bin = &bins[*bin_index];
                let mut layout_parts = Vec::new();
                if tempered {
                    let part_index = chosen[0];
                    let part = &parts[part_index];
                    let rot = tempered_rotation(bin, part).ok_or_else(|| {
                        "Внутренняя ошибка соответствия калёной детали".to_string()
                    })?;
                    let (width, height) = if rot == 0 {
                        (part.length, part.width)
                    } else {
                        (part.width, part.length)
                    };
                    placements.insert(part_index, (*bin_index, None, None, None));
                    layout_parts.push(LayoutPart {
                        part_id: part.id.clone(),
                        x: (bin.width - width) / 2,
                        y: (bin.height - height) / 2,
                        width,
                        height,
                        rot,
                    });
                } else {
                    let items: Vec<(i64, i64)> = chosen
                        .iter()
                        .map(|part_index| parts[*part_index].inflated())
                        .collect();
                    let packed = self
                        .pack(bin.inner_width(), bin.inner_height(), &items)
                        .ok_or_else(|| "Не удалось восстановить проверенный раскрой".to_string())?;
                    for (part_index, placement) in chosen.iter().zip(packed) {
                        let part = &parts[*part_index];
                        let (width, height) = if placement.rot == 0 {
                            (part.length, part.width)
                        } else {
                            (part.width, part.length)
                        };
                        let x = placement.x + TRIM;
                        let y = placement.y + TRIM;
                        placements.insert(
                            *part_index,
                            (*bin_index, Some(x), Some(y), Some(placement.rot)),
                        );
                        layout_parts.push(LayoutPart {
                            part_id: part.id.clone(),
                            x,
                            y,
                            width,
                            height,
                            rot: placement.rot,
                        });
                    }
                }
                layout_parts.sort_by(|a, b| a.part_id.cmp(&b.part_id));
                layouts.push(Layout {
                    remnant_id: bin.id.clone(),
                    material_id: bin.material_id.clone(),
                    width: bin.width,
                    height: bin.height,
                    defect: bin.defect,
                    tempered,
                    used_area: layout_parts
                        .iter()
                        .map(|part| part.width * part.height)
                        .sum(),
                    parts: layout_parts,
                });
            }
        }

        layouts.sort_by(|a, b| a.remnant_id.cmp(&b.remnant_id));
        let mut rows = Vec::with_capacity(parts.len());
        for (part_index, part) in parts.iter().enumerate() {
            if let Some((bin_index, x, y, rot)) = placements.get(&part_index) {
                rows.push(SolutionRow {
                    part_id: part.id.clone(),
                    remnant_id: bins[*bin_index].id.clone(),
                    x_mm: *x,
                    y_mm: *y,
                    rot: *rot,
                    status: "placed".to_string(),
                });
            } else {
                rows.push(SolutionRow {
                    part_id: part.id.clone(),
                    remnant_id: "NEW".to_string(),
                    x_mm: None,
                    y_mm: None,
                    rot: None,
                    status: "new".to_string(),
                });
            }
        }

        let total_area = parts.iter().map(Part::area).sum();
        let placed_area = parts
            .iter()
            .enumerate()
            .filter(|(index, _)| placements.contains_key(index))
            .map(|(_, part)| part.area())
            .sum();
        let output = SolveOutput {
            stats: Stats {
                total_parts: parts.len(),
                placed_parts: placements.len(),
                new_parts: parts.len() - placements.len(),
                total_area,
                placed_area,
                coverage: placed_area as f64 * 100.0 / total_area as f64,
                used_remnants: layouts.len(),
                iterations: executed_iterations,
            },
            rows,
            layouts,
        };
        validate_solution(bins, parts, &output)?;
        Ok(output)
    }

    #[allow(clippy::too_many_arguments)]
    fn solve_material(
        &mut self,
        bins: &[Bin],
        parts: &[Part],
        bin_indices: &[usize],
        part_indices: &[usize],
        iterations: usize,
        random: &mut StdRng,
    ) -> Result<HashMap<usize, Vec<usize>>, String> {
        let mut available = vec![false; parts.len()];
        for part_index in part_indices {
            available[*part_index] = true;
        }
        let mut assignment = HashMap::new();
        let mut initial_bins = bin_indices.to_vec();
        initial_bins.sort_by(|a, b| {
            bins[*a]
                .cap()
                .cmp(&bins[*b].cap())
                .then_with(|| bins[*a].id.cmp(&bins[*b].id))
        });
        for bin_index in initial_bins {
            let (_, chosen) = self.best_subset(&bins[bin_index], parts, &available, 3000);
            for part_index in &chosen {
                available[*part_index] = false;
            }
            assignment.insert(bin_index, chosen);
        }
        if bin_indices.len() < 2 {
            return Ok(assignment);
        }

        for _ in 0..iterations {
            let k = *[2_usize, 2, 3, 3, 4]
                .choose(random)
                .ok_or_else(|| "Не удалось выбрать размер локального поиска".to_string())?;
            let mut selected = bin_indices.to_vec();
            selected.shuffle(random);
            selected.truncate(k.min(selected.len()));
            let old_area: i64 = selected
                .iter()
                .flat_map(|bin_index| assignment.get(bin_index).into_iter().flatten())
                .map(|part_index| parts[*part_index].area())
                .sum();
            let mut local_available = available.clone();
            for bin_index in &selected {
                for part_index in assignment.get(bin_index).into_iter().flatten() {
                    local_available[*part_index] = true;
                }
            }
            if random.gen_bool(0.5) {
                let descending = random.gen_bool(0.5);
                selected.sort_by(|a, b| {
                    let ordering = bins[*a]
                        .cap()
                        .cmp(&bins[*b].cap())
                        .then_with(|| bins[*a].id.cmp(&bins[*b].id));
                    if descending {
                        ordering.reverse()
                    } else {
                        ordering
                    }
                });
            }
            let mut replacement = HashMap::new();
            let mut new_area = 0_i64;
            for bin_index in &selected {
                let (area, chosen) =
                    self.best_subset(&bins[*bin_index], parts, &local_available, 1500);
                new_area += area;
                for part_index in &chosen {
                    local_available[*part_index] = false;
                }
                replacement.insert(*bin_index, chosen);
            }
            if new_area >= old_area {
                for bin_index in &selected {
                    for part_index in assignment.get(bin_index).into_iter().flatten() {
                        available[*part_index] = true;
                    }
                }
                for bin_index in &selected {
                    let chosen = replacement.remove(bin_index).unwrap_or_default();
                    for part_index in &chosen {
                        available[*part_index] = false;
                    }
                    assignment.insert(*bin_index, chosen);
                }
            }
        }
        Ok(assignment)
    }
}

enum SearchTask {
    Enter(usize, i64, i64),
    AfterInclude(usize, i64, i64),
}

fn fits_alone(bin: &Bin, part: &Part) -> bool {
    if part.premium && bin.defect {
        return false;
    }
    let (w, h) = part.inflated();
    (w <= bin.inner_width() && h <= bin.inner_height())
        || (h <= bin.inner_width() && w <= bin.inner_height())
}

fn tempered_rotation(bin: &Bin, part: &Part) -> Option<usize> {
    if part.premium && bin.defect {
        return None;
    }
    if (part.length - bin.width).abs() <= TOL && (part.width - bin.height).abs() <= TOL {
        Some(0)
    } else if (part.length - bin.height).abs() <= TOL && (part.width - bin.width).abs() <= TOL {
        Some(1)
    } else {
        None
    }
}

fn solve_tempered(
    bins: &[Bin],
    parts: &[Part],
    bin_indices: &[usize],
    part_indices: &[usize],
) -> HashMap<usize, Vec<usize>> {
    let mut adjacency: HashMap<usize, Vec<usize>> = HashMap::new();
    for part_index in part_indices {
        adjacency.insert(
            *part_index,
            bin_indices
                .iter()
                .copied()
                .filter(|bin_index| {
                    tempered_rotation(&bins[*bin_index], &parts[*part_index]).is_some()
                })
                .collect(),
        );
    }
    let mut match_bin: HashMap<usize, usize> = HashMap::new();
    let mut match_part: HashMap<usize, usize> = HashMap::new();
    let mut ordered_parts = part_indices.to_vec();
    ordered_parts.sort_by(|a, b| {
        parts[*a]
            .area()
            .cmp(&parts[*b].area())
            .reverse()
            .then_with(|| parts[*a].id.cmp(&parts[*b].id))
    });

    for part_index in ordered_parts {
        let mut queue = VecDeque::from([part_index]);
        let mut seen_bins = HashSet::new();
        let mut parent_part: HashMap<usize, usize> = HashMap::new();
        while let Some(current_part) = queue.pop_front() {
            let mut augmented = false;
            for bin_index in adjacency.get(&current_part).into_iter().flatten() {
                if !seen_bins.insert(*bin_index) {
                    continue;
                }
                parent_part.insert(*bin_index, current_part);
                if let Some(matched_part) = match_bin.get(bin_index) {
                    queue.push_back(*matched_part);
                    continue;
                }
                let mut current_bin = *bin_index;
                let mut current = current_part;
                loop {
                    let previous_bin = match_part.get(&current).copied();
                    match_bin.insert(current_bin, current);
                    match_part.insert(current, current_bin);
                    match previous_bin {
                        Some(previous) => {
                            current = parent_part[&previous];
                            current_bin = previous;
                        }
                        None => break,
                    }
                }
                augmented = true;
                break;
            }
            if augmented {
                break;
            }
        }
    }
    bin_indices
        .iter()
        .map(|bin_index| {
            let chosen = match_bin
                .get(bin_index)
                .map(|part_index| vec![*part_index])
                .unwrap_or_default();
            (*bin_index, chosen)
        })
        .collect()
}

fn place(
    free: &[(i64, i64, i64, i64)],
    width: i64,
    height: i64,
    heuristic: usize,
) -> Option<(i64, i64, i64, i64, usize)> {
    let mut best: Option<((i64, i64), i64, i64, i64, i64, usize)> = None;
    for (fx, fy, fw, fh) in free {
        for (rot, (a, b)) in [(width, height), (height, width)].into_iter().enumerate() {
            if a <= *fw && b <= *fh {
                let score = match heuristic {
                    0 => ((*fw - a).min(*fh - b), (*fw - a).max(*fh - b)),
                    1 => (*fw * *fh - a * b, (*fw - a).min(*fh - b)),
                    2 => (*fy + b, *fx),
                    _ => (*fx + a, *fy),
                };
                if best.map(|current| score < current.0).unwrap_or(true) {
                    best = Some((score, *fx, *fy, a, b, rot));
                }
            }
            if width == height {
                break;
            }
        }
    }
    best.map(|(_, x, y, w, h, rot)| (x, y, w, h, rot))
}

fn split_free(
    free: &[(i64, i64, i64, i64)],
    x: i64,
    y: i64,
    width: i64,
    height: i64,
) -> Vec<(i64, i64, i64, i64)> {
    let mut output = Vec::new();
    for (fx, fy, fw, fh) in free {
        if x >= fx + fw || x + width <= *fx || y >= fy + fh || y + height <= *fy {
            output.push((*fx, *fy, *fw, *fh));
            continue;
        }
        if x > *fx {
            output.push((*fx, *fy, x - fx, *fh));
        }
        if x + width < fx + fw {
            output.push((x + width, *fy, fx + fw - x - width, *fh));
        }
        if y > *fy {
            output.push((*fx, *fy, *fw, y - fy));
        }
        if y + height < fy + fh {
            output.push((*fx, y + height, *fw, fy + fh - y - height));
        }
    }
    let mut result = Vec::new();
    for (i, a) in output.iter().enumerate() {
        let mut inside = false;
        for (j, b) in output.iter().enumerate() {
            if i != j
                && a.0 >= b.0
                && a.1 >= b.1
                && a.0 + a.2 <= b.0 + b.2
                && a.1 + a.3 <= b.1 + b.3
                && (a != b || i > j)
            {
                inside = true;
                break;
            }
        }
        if !inside {
            result.push(*a);
        }
    }
    result
}

fn try_order(
    bw: i64,
    bh: i64,
    items: &[(i64, i64)],
    order: &[usize],
    heuristic: usize,
) -> Option<Vec<Placement>> {
    let mut free = vec![(0, 0, bw, bh)];
    let mut positions = vec![None; items.len()];
    for index in order {
        let (width, height) = items[*index];
        let (x, y, w, h, rot) = place(&free, width, height, heuristic)?;
        positions[*index] = Some(Placement { x, y, rot });
        free = split_free(&free, x, y, w, h);
    }
    positions.into_iter().collect()
}

fn pack_canonical(bw: i64, bh: i64, items: &[(i64, i64)]) -> Option<Vec<Placement>> {
    if bw <= 0 || bh <= 0 || items.iter().map(|(w, h)| w * h).sum::<i64>() > bw * bh {
        return None;
    }
    if items
        .iter()
        .any(|(w, h)| !((*w <= bw && *h <= bh) || (*h <= bw && *w <= bh)))
    {
        return None;
    }
    let n = items.len();
    let mut orders = Vec::new();
    if n <= 4 {
        orders = permutations(n);
    } else {
        let mut add_order = |order: Vec<usize>| orders.push(order);
        let mut order: Vec<usize> = (0..n).collect();
        order.sort_by_key(|i| Reverse(items[*i].0 * items[*i].1));
        add_order(order);
        order = (0..n).collect();
        order.sort_by_key(|i| Reverse(items[*i].0.max(items[*i].1)));
        add_order(order);
        order = (0..n).collect();
        order.sort_by_key(|i| Reverse(items[*i].0.min(items[*i].1)));
        add_order(order);
        order = (0..n).collect();
        order.sort_by_key(|i| Reverse(items[*i].0 + items[*i].1));
        add_order(order);
        order = (0..n).collect();
        order.sort_by_key(|i| Reverse(items[*i].0));
        add_order(order);
        order = (0..n).collect();
        order.sort_by_key(|i| Reverse(items[*i].1));
        add_order(order);
        drop(add_order);
        let mut random = StdRng::seed_from_u64(n as u64 * 7919 + bw as u64);
        for _ in 0..12 {
            let mut order: Vec<usize> = (0..n).collect();
            order.shuffle(&mut random);
            orders.push(order);
        }
        if n <= 7 {
            orders.extend(permutations(n));
        }
    }
    let mut seen = HashSet::new();
    for order in orders {
        let signature: Vec<(i64, i64)> = order.iter().map(|i| items[*i]).collect();
        if !seen.insert(signature) {
            continue;
        }
        for heuristic in 0..4 {
            if let Some(result) = try_order(bw, bh, items, &order, heuristic) {
                return Some(result);
            }
        }
    }
    None
}

fn permutations(n: usize) -> Vec<Vec<usize>> {
    let mut current: Vec<usize> = (0..n).collect();
    let mut output = vec![current.clone()];
    while next_permutation(&mut current) {
        output.push(current.clone());
    }
    output
}

fn next_permutation(values: &mut [usize]) -> bool {
    if values.len() < 2 {
        return false;
    }
    let Some(pivot) = (0..values.len() - 1)
        .rev()
        .find(|i| values[*i] < values[*i + 1])
    else {
        values.reverse();
        return false;
    };
    let successor = (pivot + 1..values.len())
        .rev()
        .find(|i| values[*i] > values[pivot])
        .expect("permutation successor");
    values.swap(pivot, successor);
    values[pivot + 1..].reverse();
    true
}

fn validate_solution(bins: &[Bin], parts: &[Part], output: &SolveOutput) -> Result<(), String> {
    let bin_map: HashMap<&str, &Bin> = bins.iter().map(|bin| (bin.id.as_str(), bin)).collect();
    let part_map: HashMap<&str, &Part> =
        parts.iter().map(|part| (part.id.as_str(), part)).collect();
    let mut seen = HashSet::new();
    let mut coordinates = HashMap::new();
    for layout in &output.layouts {
        let bin = bin_map
            .get(layout.remnant_id.as_str())
            .ok_or_else(|| "Раскрой ссылается на неизвестный остаток".to_string())?;
        if layout.tempered && layout.parts.len() != 1 {
            return Err("На калёном остатке размещено больше одной детали".to_string());
        }
        for part in &layout.parts {
            if !seen.insert(part.part_id.as_str()) {
                return Err(format!("Деталь {} размещена несколько раз", part.part_id));
            }
            let source = part_map
                .get(part.part_id.as_str())
                .ok_or_else(|| "Раскрой ссылается на неизвестную деталь".to_string())?;
            if source.material_id != bin.material_id || (source.premium && bin.defect) {
                return Err(format!(
                    "Нарушены ограничения материала для {}",
                    part.part_id
                ));
            }
            if layout.tempered {
                if tempered_rotation(bin, source) != Some(part.rot) {
                    return Err(format!("Неверный поворот калёной детали {}", part.part_id));
                }
            } else {
                let (expected_width, expected_height) = if part.rot == 0 {
                    (source.length, source.width)
                } else {
                    (source.width, source.length)
                };
                if part.width != expected_width
                    || part.height != expected_height
                    || part.x < TRIM
                    || part.y < TRIM
                    || part.x + part.width > bin.width - TRIM
                    || part.y + part.height > bin.height - TRIM
                {
                    return Err(format!(
                        "Деталь {} выходит за границы остатка",
                        part.part_id
                    ));
                }
                for other in &layout.parts {
                    if other.part_id == part.part_id {
                        continue;
                    }
                    let separated = part.x + part.width + GAP <= other.x
                        || other.x + other.width + GAP <= part.x
                        || part.y + part.height + GAP <= other.y
                        || other.y + other.height + GAP <= part.y;
                    if !separated {
                        return Err(format!(
                            "Детали {} и {} пересекаются",
                            part.part_id, other.part_id
                        ));
                    }
                }
            }
            coordinates.insert(
                part.part_id.as_str(),
                (layout.remnant_id.as_str(), part.x, part.y, part.rot),
            );
        }
    }
    for row in &output.rows {
        match (row.status.as_str(), coordinates.get(row.part_id.as_str())) {
            ("placed", Some((remnant_id, x, y, rot))) => {
                if row.remnant_id != *remnant_id {
                    return Err(format!("Неверный остаток в строке {}", row.part_id));
                }
                let bin = bin_map[row.remnant_id.as_str()];
                if !bin.tempered
                    && (row.x_mm != Some(*x) || row.y_mm != Some(*y) || row.rot != Some(*rot))
                {
                    return Err(format!("Неверные координаты в строке {}", row.part_id));
                }
            }
            ("new", None) => {}
            _ => return Err(format!("Противоречивый статус детали {}", row.part_id)),
        }
    }
    Ok(())
}

fn spreadsheet_safe(value: &str) -> String {
    match value.chars().next() {
        Some('=' | '+' | '-' | '@' | '\t' | '\r' | '\n') => format!("'{value}"),
        _ => value.to_string(),
    }
}

pub fn solution_csv(output: &SolveOutput) -> Result<String, String> {
    let mut writer = csv::Writer::from_writer(Vec::new());
    writer
        .write_record(["part_id", "remnant_id", "x_mm", "y_mm", "rot"])
        .map_err(|error| error.to_string())?;
    for row in &output.rows {
        let part_id = spreadsheet_safe(&row.part_id);
        let remnant_id = spreadsheet_safe(&row.remnant_id);
        let x = row.x_mm.map(|value| value.to_string()).unwrap_or_default();
        let y = row.y_mm.map(|value| value.to_string()).unwrap_or_default();
        let rot = row.rot.map(|value| value.to_string()).unwrap_or_default();
        writer
            .write_record([
                part_id.as_str(),
                remnant_id.as_str(),
                x.as_str(),
                y.as_str(),
                rot.as_str(),
            ])
            .map_err(|error| error.to_string())?;
    }
    writer.flush().map_err(|error| error.to_string())?;
    String::from_utf8(writer.into_inner().map_err(|error| error.to_string())?)
        .map_err(|error| error.to_string())
}
