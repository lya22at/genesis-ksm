use crate::optimizer::{Bin, Material, Part};
use csv::{ReaderBuilder, StringRecord, Trim};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};

const MAX_FILE_BYTES: usize = 4 * 1024 * 1024;
const MAX_STOCK_ROWS: usize = 5000;
const MAX_ORDER_ROWS: usize = 5000;
const MAX_MATERIAL_ROWS: usize = 500;
const MAX_DIMENSION: i64 = 1_000_000;

#[derive(Clone, Deserialize, Serialize)]
pub struct CsvFiles {
    pub stock: String,
    pub orders: String,
    pub materials: String,
}

#[derive(Deserialize)]
pub struct SolveRequest {
    #[serde(flatten)]
    pub files: CsvFiles,
    #[serde(default = "default_iterations")]
    pub iterations: usize,
}

fn default_iterations() -> usize {
    600
}

#[derive(Serialize)]
pub struct ValidationIssue {
    pub file: String,
    pub row: Option<usize>,
    pub field: Option<String>,
    pub message: String,
}

impl ValidationIssue {
    fn new(
        file: &str,
        row: Option<usize>,
        field: Option<&str>,
        message: impl Into<String>,
    ) -> Self {
        Self {
            file: file.to_string(),
            row,
            field: field.map(str::to_string),
            message: message.into(),
        }
    }
}

#[derive(Serialize)]
pub struct InputSummary {
    pub stock_rows: usize,
    pub order_rows: usize,
    pub material_rows: usize,
}

pub struct InputData {
    pub bins: Vec<Bin>,
    pub parts: Vec<Part>,
    pub materials: Vec<Material>,
}

impl InputData {
    pub fn summary(&self) -> InputSummary {
        InputSummary {
            stock_rows: self.bins.len(),
            order_rows: self.parts.len(),
            material_rows: self.materials.len(),
        }
    }
}

struct CsvTable {
    headers: HashMap<String, usize>,
    rows: Vec<(usize, StringRecord)>,
}

impl CsvTable {
    fn value<'a>(&self, row: &'a StringRecord, field: &str) -> &'a str {
        row.get(self.headers[field]).unwrap_or("")
    }
}

pub fn parse_input(files: &CsvFiles) -> Result<InputData, Vec<ValidationIssue>> {
    let mut issues = Vec::new();
    let materials_table = read_table(
        &files.materials,
        "materials.csv",
        &["material_id", "закалённое"],
        MAX_MATERIAL_ROWS,
        &mut issues,
    );
    let stock_table = read_table(
        &files.stock,
        "stock.csv",
        &[
            "remnant_id",
            "material_id",
            "длина_мм",
            "ширина_мм",
            "дефект",
        ],
        MAX_STOCK_ROWS,
        &mut issues,
    );
    let orders_table = read_table(
        &files.orders,
        "orders.csv",
        &["part_id", "material_id", "длина_мм", "ширина_мм", "премиум"],
        MAX_ORDER_ROWS,
        &mut issues,
    );
    if !issues.is_empty() {
        return Err(issues);
    }
    let materials_table = materials_table.expect("validated materials table");
    let stock_table = stock_table.expect("validated stock table");
    let orders_table = orders_table.expect("validated orders table");

    let mut materials = Vec::new();
    let mut material_ids = HashSet::new();
    for (line, row) in &materials_table.rows {
        let id = materials_table.value(row, "material_id");
        if !valid_id(id) {
            issues.push(ValidationIssue::new(
                "materials.csv",
                Some(*line),
                Some("material_id"),
                "Введите непустой ID длиной до 128 символов без управляющих символов",
            ));
        }
        if !material_ids.insert(id.to_string()) {
            issues.push(ValidationIssue::new(
                "materials.csv",
                Some(*line),
                Some("material_id"),
                format!("Материал {id} повторяется"),
            ));
        }
        let tempered = parse_flag(
            materials_table.value(row, "закалённое"),
            "materials.csv",
            *line,
            "закалённое",
            &mut issues,
        );
        materials.push(Material {
            id: id.to_string(),
            tempered: tempered.unwrap_or(false),
        });
    }
    let tempered_by_id: HashMap<&str, bool> = materials
        .iter()
        .map(|material| (material.id.as_str(), material.tempered))
        .collect();

    let mut bins = Vec::new();
    let mut bin_ids = HashSet::new();
    for (line, row) in &stock_table.rows {
        let id = stock_table.value(row, "remnant_id");
        let material_id = stock_table.value(row, "material_id");
        if !valid_id(id) {
            issues.push(ValidationIssue::new(
                "stock.csv",
                Some(*line),
                Some("remnant_id"),
                "Введите непустой ID длиной до 128 символов без управляющих символов",
            ));
        }
        if !bin_ids.insert(id.to_string()) {
            issues.push(ValidationIssue::new(
                "stock.csv",
                Some(*line),
                Some("remnant_id"),
                format!("Остаток {id} повторяется"),
            ));
        }
        if !tempered_by_id.contains_key(material_id) {
            issues.push(ValidationIssue::new(
                "stock.csv",
                Some(*line),
                Some("material_id"),
                format!("Материал {material_id} отсутствует в materials.csv"),
            ));
        }
        let width = parse_dimension(
            stock_table.value(row, "длина_мм"),
            "stock.csv",
            *line,
            "длина_мм",
            &mut issues,
        );
        let height = parse_dimension(
            stock_table.value(row, "ширина_мм"),
            "stock.csv",
            *line,
            "ширина_мм",
            &mut issues,
        );
        let defect = parse_flag(
            stock_table.value(row, "дефект"),
            "stock.csv",
            *line,
            "дефект",
            &mut issues,
        );
        bins.push(Bin {
            id: id.to_string(),
            material_id: material_id.to_string(),
            width: width.unwrap_or(1),
            height: height.unwrap_or(1),
            defect: defect.unwrap_or(false),
            tempered: tempered_by_id.get(material_id).copied().unwrap_or(false),
        });
    }

    let mut parts = Vec::new();
    let mut part_ids = HashSet::new();
    for (line, row) in &orders_table.rows {
        let id = orders_table.value(row, "part_id");
        let material_id = orders_table.value(row, "material_id");
        if !valid_id(id) {
            issues.push(ValidationIssue::new(
                "orders.csv",
                Some(*line),
                Some("part_id"),
                "Введите непустой ID длиной до 128 символов без управляющих символов",
            ));
        }
        if !part_ids.insert(id.to_string()) {
            issues.push(ValidationIssue::new(
                "orders.csv",
                Some(*line),
                Some("part_id"),
                format!("Деталь {id} повторяется"),
            ));
        }
        if !tempered_by_id.contains_key(material_id) {
            issues.push(ValidationIssue::new(
                "orders.csv",
                Some(*line),
                Some("material_id"),
                format!("Материал {material_id} отсутствует в materials.csv"),
            ));
        }
        let length = parse_dimension(
            orders_table.value(row, "длина_мм"),
            "orders.csv",
            *line,
            "длина_мм",
            &mut issues,
        );
        let width = parse_dimension(
            orders_table.value(row, "ширина_мм"),
            "orders.csv",
            *line,
            "ширина_мм",
            &mut issues,
        );
        let premium = parse_flag(
            orders_table.value(row, "премиум"),
            "orders.csv",
            *line,
            "премиум",
            &mut issues,
        );
        parts.push(Part {
            id: id.to_string(),
            material_id: material_id.to_string(),
            length: length.unwrap_or(1),
            width: width.unwrap_or(1),
            premium: premium.unwrap_or(false),
        });
    }

    if issues.is_empty() {
        Ok(InputData {
            bins,
            parts,
            materials,
        })
    } else {
        issues.truncate(100);
        Err(issues)
    }
}

fn read_table(
    content: &str,
    file: &str,
    required: &[&str],
    row_limit: usize,
    issues: &mut Vec<ValidationIssue>,
) -> Option<CsvTable> {
    if content.len() > MAX_FILE_BYTES {
        issues.push(ValidationIssue::new(
            file,
            None,
            None,
            "Размер одного CSV не должен превышать 4 МБ",
        ));
        return None;
    }
    let content = content.strip_prefix('\u{feff}').unwrap_or(content);
    let mut reader = ReaderBuilder::new()
        .trim(Trim::All)
        .from_reader(content.as_bytes());
    let header_record = match reader.headers() {
        Ok(headers) => headers.clone(),
        Err(error) => {
            issues.push(ValidationIssue::new(
                file,
                error.position().map(|position| position.line() as usize),
                None,
                format!("Не удалось прочитать заголовок: {error}"),
            ));
            return None;
        }
    };
    let mut headers = HashMap::new();
    let mut valid = true;
    for (index, header) in header_record.iter().enumerate() {
        if headers.insert(header.to_string(), index).is_some() {
            issues.push(ValidationIssue::new(
                file,
                Some(1),
                Some(header),
                format!("Колонка {header} повторяется"),
            ));
            valid = false;
        }
    }
    for field in required {
        if !headers.contains_key(*field) {
            issues.push(ValidationIssue::new(
                file,
                Some(1),
                Some(field),
                format!("Отсутствует обязательная колонка {field}"),
            ));
            valid = false;
        }
    }
    if !valid {
        return None;
    }
    let mut rows = Vec::new();
    for result in reader.records() {
        match result {
            Ok(record) => {
                let line = record
                    .position()
                    .map(|position| position.line() as usize)
                    .unwrap_or(rows.len() + 2);
                rows.push((line, record));
                if rows.len() > row_limit {
                    issues.push(ValidationIssue::new(
                        file,
                        Some(line),
                        None,
                        format!("Допускается не больше {row_limit} строк"),
                    ));
                    return None;
                }
            }
            Err(error) => {
                issues.push(ValidationIssue::new(
                    file,
                    error.position().map(|position| position.line() as usize),
                    None,
                    format!("Ошибка структуры CSV: {error}"),
                ));
            }
        }
    }
    if rows.is_empty() {
        issues.push(ValidationIssue::new(
            file,
            None,
            None,
            "Добавьте хотя бы одну строку данных",
        ));
        return None;
    }
    Some(CsvTable { headers, rows })
}

fn valid_id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 128 && !value.chars().any(char::is_control)
}

fn parse_dimension(
    value: &str,
    file: &str,
    line: usize,
    field: &str,
    issues: &mut Vec<ValidationIssue>,
) -> Option<i64> {
    match value.parse::<i64>() {
        Ok(dimension) if (1..=MAX_DIMENSION).contains(&dimension) => Some(dimension),
        _ => {
            issues.push(ValidationIssue::new(
                file,
                Some(line),
                Some(field),
                format!("Ожидается целое число от 1 до {MAX_DIMENSION}"),
            ));
            None
        }
    }
}

fn parse_flag(
    value: &str,
    file: &str,
    line: usize,
    field: &str,
    issues: &mut Vec<ValidationIssue>,
) -> Option<bool> {
    match value {
        "0" => Some(false),
        "1" => Some(true),
        _ => {
            issues.push(ValidationIssue::new(
                file,
                Some(line),
                Some(field),
                "Используйте строго 0 или 1",
            ));
            None
        }
    }
}
