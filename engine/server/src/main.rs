mod csv_input;
mod optimizer;

use axum::extract::DefaultBodyLimit;
use axum::http::StatusCode;
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use csv_input::{parse_input, CsvFiles, InputSummary, SolveRequest, ValidationIssue};
use optimizer::{solution_csv, Layout, Optimizer, SolutionRow, SolveOutput, Stats};
use serde::Serialize;
use std::path::PathBuf;
use std::time::Instant;
use tower_http::cors::CorsLayer;
use tower_http::services::{ServeDir, ServeFile};

/// Верхний предел шагов локального поиска.
const MAX_ITERATIONS: usize = 10_000;

/// Запуск без сервера: cutting-engine solve stock.csv orders.csv materials.csv solution.csv [шагов]
/// В stdout одна строка JSON со статистикой и схемами. Код 0: готово, 2: ошибка во входных данных, 3: ошибка расчёта.
fn run_cli(args: &[String]) -> i32 {
    if args.len() < 4 {
        eprintln!("запуск: cutting-engine solve stock.csv orders.csv materials.csv solution.csv [шагов до 10000]");
        return 2;
    }
    let read = |path: &String| -> Result<String, String> {
        let bytes = std::fs::read(path).map_err(|error| format!("{path}: {error}"))?;
        let text = String::from_utf8(bytes).map_err(|_| format!("{path}: файл не в кодировке UTF-8"))?;
        Ok(text.trim_start_matches('\u{feff}').to_string())
    };
    let iterations = match args.get(4).map(|value| value.parse::<usize>()) {
        None => MAX_ITERATIONS,
        Some(Ok(value)) if value <= MAX_ITERATIONS => value,
        _ => {
            eprintln!("число шагов должно быть от 0 до {MAX_ITERATIONS}");
            return 2;
        }
    };
    let files = match (read(&args[0]), read(&args[1]), read(&args[2])) {
        (Ok(stock), Ok(orders), Ok(materials)) => CsvFiles { stock, orders, materials },
        (stock, orders, materials) => {
            for error in [stock.err(), orders.err(), materials.err()].into_iter().flatten() {
                eprintln!("{error}");
            }
            return 2;
        }
    };
    let input = match parse_input(&files) {
        Ok(input) => input,
        Err(issues) => {
            eprintln!("{}", serde_json::to_string(&issues).unwrap_or_default());
            return 2;
        }
    };
    let mut optimizer = Optimizer::new();
    let output = match optimizer.solve(&input.bins, &input.parts, &input.materials, iterations) {
        Ok(output) => output,
        Err(error) => {
            eprintln!("{error}");
            return 3;
        }
    };
    let csv = match solution_csv(&output) {
        Ok(csv) => csv,
        Err(error) => {
            eprintln!("{error}");
            return 3;
        }
    };
    if let Err(error) = std::fs::write(&args[3], csv) {
        eprintln!("{}: {error}", args[3]);
        return 3;
    }
    println!(
        "{}",
        serde_json::json!({"stats": output.stats, "layouts": output.layouts})
    );
    0
}

#[derive(Serialize)]
struct HealthResponse {
    status: &'static str,
    engine: &'static str,
    algorithm: &'static str,
}

#[derive(Serialize)]
struct ValidateResponse {
    valid: bool,
    summary: InputSummary,
}

#[derive(Serialize)]
struct SolveResponse {
    solution: Vec<SolutionRow>,
    layouts: Vec<Layout>,
    stats: Stats,
    solution_csv: String,
    elapsed_ms: u128,
    warnings: Vec<String>,
}

#[derive(Serialize)]
struct ErrorResponse {
    error: ErrorBody,
}

#[derive(Serialize)]
struct ErrorBody {
    code: String,
    message: String,
    details: Vec<ValidationIssue>,
}

struct AppError {
    status: StatusCode,
    code: String,
    message: String,
    details: Vec<ValidationIssue>,
}

impl AppError {
    fn validation(details: Vec<ValidationIssue>) -> Self {
        Self {
            status: StatusCode::UNPROCESSABLE_ENTITY,
            code: "validation_failed".to_string(),
            message: format!("Проверьте CSV: найдено ошибок: {}", details.len()),
            details,
        }
    }

    fn bad_request(message: impl Into<String>) -> Self {
        Self {
            status: StatusCode::BAD_REQUEST,
            code: "bad_request".to_string(),
            message: message.into(),
            details: Vec::new(),
        }
    }

    fn internal(message: impl Into<String>) -> Self {
        Self {
            status: StatusCode::INTERNAL_SERVER_ERROR,
            code: "internal_error".to_string(),
            message: message.into(),
            details: Vec::new(),
        }
    }
}

impl IntoResponse for AppError {
    fn into_response(self) -> Response {
        (
            self.status,
            Json(ErrorResponse {
                error: ErrorBody {
                    code: self.code,
                    message: self.message,
                    details: self.details,
                },
            }),
        )
            .into_response()
    }
}

async fn health() -> Json<HealthResponse> {
    Json(HealthResponse {
        status: "ok",
        engine: "rust",
        algorithm: "heuristic",
    })
}

async fn demo() -> Json<CsvFiles> {
    Json(CsvFiles {
        stock: include_str!("../../examples/stock.csv").to_string(),
        orders: include_str!("../../examples/orders.csv").to_string(),
        materials: include_str!("../../examples/materials.csv").to_string(),
    })
}

async fn validate(Json(files): Json<CsvFiles>) -> Result<Json<ValidateResponse>, AppError> {
    let input = parse_input(&files).map_err(AppError::validation)?;
    Ok(Json(ValidateResponse {
        valid: true,
        summary: input.summary(),
    }))
}

async fn solve(Json(request): Json<SolveRequest>) -> Result<Json<SolveResponse>, AppError> {
    if request.iterations > MAX_ITERATIONS {
        return Err(AppError::bad_request(
            "Количество итераций должно быть от 0 до 10000",
        ));
    }
    let started = Instant::now();
    let output = tokio::task::spawn_blocking(move || {
        let input = parse_input(&request.files).map_err(AppError::validation)?;
        let mut optimizer = Optimizer::new();
        let output = optimizer
            .solve(
                &input.bins,
                &input.parts,
                &input.materials,
                request.iterations,
            )
            .map_err(AppError::internal)?;
        solution_csv(&output)
            .map(|csv| (output, csv))
            .map_err(AppError::internal)
    })
    .await
    .map_err(|error| AppError::internal(format!("Ошибка вычислительного потока: {error}")))??;
    let (output, csv) = output;
    let SolveOutput {
        rows,
        layouts,
        stats,
    } = output;
    let mut warnings = Vec::new();
    if stats.new_parts > 0 {
        warnings.push(format!(
            "{} деталей не размещены этой эвристикой. Это не доказывает отсутствие другого раскроя.",
            stats.new_parts
        ));
    }
    Ok(Json(SolveResponse {
        solution: rows,
        layouts,
        stats,
        solution_csv: csv,
        elapsed_ms: started.elapsed().as_millis(),
        warnings,
    }))
}

#[tokio::main]
async fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.first().map(String::as_str) == Some("solve") {
        std::process::exit(run_cli(&args[1..]));
    }
    let web_root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../web/dist");
    let index = web_root.join("index.html");
    let app = Router::new()
        .route("/api/health", get(health))
        .route("/api/demo", get(demo))
        .route("/api/validate", post(validate))
        .route("/api/solve", post(solve))
        .fallback_service(ServeDir::new(&web_root).not_found_service(ServeFile::new(index)))
        .layer(DefaultBodyLimit::max(26 * 1024 * 1024))
        .layer(CorsLayer::permissive());
    let bind = std::env::var("CUTTING_BIND").unwrap_or_else(|_| "127.0.0.1:3001".to_string());
    let listener = tokio::net::TcpListener::bind(&bind)
        .await
        .expect("Не удалось открыть порт Rust API");
    eprintln!("Rust API: http://{bind}");
    axum::serve(listener, app)
        .await
        .expect("Ошибка HTTP сервера");
}
