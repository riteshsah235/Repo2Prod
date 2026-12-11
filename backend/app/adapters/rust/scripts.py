"""Rust sources Repo2Prod generates: the JSON helpers, the recording harness and the service.

Everything uses the standard library only, so the generated code adds no dependencies to the
user's Cargo.toml and builds offline.
"""

# Turns return values into JSON text. `None` means "cannot be recorded" (NaN, infinity).
TO_JSON = r"""
pub trait R2pJson {
    fn r2p_json(&self) -> Option<String>;
}

macro_rules! r2p_json_int {
    ($($t:ty),*) => {$(
        impl R2pJson for $t {
            fn r2p_json(&self) -> Option<String> {
                Some(self.to_string())
            }
        }
    )*};
}
r2p_json_int!(i8, i16, i32, i64, i128, isize, u8, u16, u32, u64, u128, usize);

macro_rules! r2p_json_float {
    ($($t:ty),*) => {$(
        impl R2pJson for $t {
            fn r2p_json(&self) -> Option<String> {
                if !self.is_finite() {
                    return None;
                }
                Some(format!("{:?}", self))
            }
        }
    )*};
}
r2p_json_float!(f32, f64);

impl R2pJson for bool {
    fn r2p_json(&self) -> Option<String> {
        Some(self.to_string())
    }
}

impl R2pJson for char {
    fn r2p_json(&self) -> Option<String> {
        Some(r2p_quote(&self.to_string()))
    }
}

impl R2pJson for str {
    fn r2p_json(&self) -> Option<String> {
        Some(r2p_quote(self))
    }
}

impl R2pJson for String {
    fn r2p_json(&self) -> Option<String> {
        Some(r2p_quote(self))
    }
}

impl<T: R2pJson + ?Sized> R2pJson for &T {
    fn r2p_json(&self) -> Option<String> {
        (**self).r2p_json()
    }
}

impl<T: R2pJson> R2pJson for [T] {
    fn r2p_json(&self) -> Option<String> {
        let items: Option<Vec<String>> = self.iter().map(|v| v.r2p_json()).collect();
        Some(format!("[{}]", items?.join(",")))
    }
}

impl<T: R2pJson> R2pJson for Vec<T> {
    fn r2p_json(&self) -> Option<String> {
        self.as_slice().r2p_json()
    }
}

impl<T: R2pJson> R2pJson for Option<T> {
    fn r2p_json(&self) -> Option<String> {
        match self {
            Some(v) => v.r2p_json(),
            None => Some("null".to_string()),
        }
    }
}

impl<A: R2pJson, B: R2pJson> R2pJson for (A, B) {
    fn r2p_json(&self) -> Option<String> {
        Some(format!("[{},{}]", self.0.r2p_json()?, self.1.r2p_json()?))
    }
}

impl<A: R2pJson, B: R2pJson, C: R2pJson> R2pJson for (A, B, C) {
    fn r2p_json(&self) -> Option<String> {
        Some(format!(
            "[{},{},{}]",
            self.0.r2p_json()?,
            self.1.r2p_json()?,
            self.2.r2p_json()?
        ))
    }
}

/// Error text: Debug output, without the quotes Debug puts around plain strings.
pub fn r2p_err<E: std::fmt::Debug>(e: E) -> String {
    let text = format!("{:?}", e);
    match text.strip_prefix('"').and_then(|t| t.strip_suffix('"')) {
        Some(inner) => inner.replace("\\\"", "\""),
        None => text,
    }
}

pub fn r2p_quote(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}
"""

# A small JSON reader for request bodies (objects, arrays, strings, numbers, booleans, null).
FROM_JSON = r"""
#[derive(Debug, Clone, PartialEq)]
pub enum Json {
    Null,
    Bool(bool),
    Num(f64),
    Str(String),
    Arr(Vec<Json>),
    Obj(Vec<(String, Json)>),
}

impl Json {
    pub fn parse(text: &str) -> Result<Json, String> {
        let mut p = Parser { s: text.as_bytes(), i: 0 };
        let value = p.value()?;
        p.ws();
        if p.i != p.s.len() {
            return Err("trailing characters after JSON".into());
        }
        Ok(value)
    }

    pub fn get(&self, key: &str) -> Option<&Json> {
        match self {
            Json::Obj(items) => items.iter().find(|(k, _)| k == key).map(|(_, v)| v),
            _ => None,
        }
    }

    pub fn as_i64(&self, name: &str) -> Result<i64, String> {
        match self {
            Json::Num(n) if n.fract() == 0.0 && n.abs() < 9.0e15 => Ok(*n as i64),
            _ => Err(format!("'{}' must be an integer", name)),
        }
    }

    pub fn as_f64(&self, name: &str) -> Result<f64, String> {
        match self {
            Json::Num(n) => Ok(*n),
            _ => Err(format!("'{}' must be a number", name)),
        }
    }

    pub fn as_bool(&self, name: &str) -> Result<bool, String> {
        match self {
            Json::Bool(b) => Ok(*b),
            _ => Err(format!("'{}' must be true or false", name)),
        }
    }

    pub fn as_string(&self, name: &str) -> Result<String, String> {
        match self {
            Json::Str(s) => Ok(s.clone()),
            _ => Err(format!("'{}' must be a string", name)),
        }
    }

    pub fn as_array(&self, name: &str) -> Result<&Vec<Json>, String> {
        match self {
            Json::Arr(items) => Ok(items),
            _ => Err(format!("'{}' must be an array", name)),
        }
    }
}

struct Parser<'a> {
    s: &'a [u8],
    i: usize,
}

impl Parser<'_> {
    fn ws(&mut self) {
        while self.i < self.s.len() && matches!(self.s[self.i], b' ' | b'\n' | b'\r' | b'\t') {
            self.i += 1;
        }
    }

    fn eat(&mut self, word: &str) -> bool {
        if self.s[self.i..].starts_with(word.as_bytes()) {
            self.i += word.len();
            true
        } else {
            false
        }
    }

    fn value(&mut self) -> Result<Json, String> {
        self.ws();
        let c = *self.s.get(self.i).ok_or("unexpected end of JSON")?;
        match c {
            b'{' => {
                self.i += 1;
                let mut items = Vec::new();
                self.ws();
                if self.eat("}") {
                    return Ok(Json::Obj(items));
                }
                loop {
                    self.ws();
                    let key = match self.value()? {
                        Json::Str(k) => k,
                        _ => return Err("object keys must be strings".into()),
                    };
                    self.ws();
                    if !self.eat(":") {
                        return Err("expected ':'".into());
                    }
                    items.push((key, self.value()?));
                    self.ws();
                    if self.eat("}") {
                        return Ok(Json::Obj(items));
                    }
                    if !self.eat(",") {
                        return Err("expected ',' or '}'".into());
                    }
                }
            }
            b'[' => {
                self.i += 1;
                let mut items = Vec::new();
                self.ws();
                if self.eat("]") {
                    return Ok(Json::Arr(items));
                }
                loop {
                    items.push(self.value()?);
                    self.ws();
                    if self.eat("]") {
                        return Ok(Json::Arr(items));
                    }
                    if !self.eat(",") {
                        return Err("expected ',' or ']'".into());
                    }
                }
            }
            b'"' => {
                self.i += 1;
                let mut out = String::new();
                loop {
                    let c = *self.s.get(self.i).ok_or("unterminated string")?;
                    self.i += 1;
                    match c {
                        b'"' => return Ok(Json::Str(out)),
                        b'\\' => {
                            let e = *self.s.get(self.i).ok_or("bad escape")?;
                            self.i += 1;
                            match e {
                                b'n' => out.push('\n'),
                                b't' => out.push('\t'),
                                b'r' => out.push('\r'),
                                b'b' => out.push('\u{8}'),
                                b'f' => out.push('\u{c}'),
                                b'u' => {
                                    let hex = std::str::from_utf8(
                                        self.s.get(self.i..self.i + 4).ok_or("bad \\u escape")?,
                                    )
                                    .map_err(|_| "bad \\u escape")?;
                                    let code =
                                        u32::from_str_radix(hex, 16).map_err(|_| "bad \\u escape")?;
                                    self.i += 4;
                                    out.push(char::from_u32(code).unwrap_or('\u{fffd}'));
                                }
                                other => out.push(other as char),
                            }
                        }
                        _ => {
                            let start = self.i - 1;
                            let mut end = self.i;
                            while end < self.s.len() && self.s[end] != b'"' && self.s[end] != b'\\' {
                                end += 1;
                            }
                            out.push_str(
                                std::str::from_utf8(&self.s[start..end])
                                    .map_err(|_| "invalid UTF-8")?,
                            );
                            self.i = end;
                        }
                    }
                }
            }
            b't' if self.eat("true") => Ok(Json::Bool(true)),
            b'f' if self.eat("false") => Ok(Json::Bool(false)),
            b'n' if self.eat("null") => Ok(Json::Null),
            _ => {
                let start = self.i;
                while self.i < self.s.len()
                    && matches!(self.s[self.i], b'-' | b'+' | b'.' | b'e' | b'E' | b'0'..=b'9')
                {
                    self.i += 1;
                }
                std::str::from_utf8(&self.s[start..self.i])
                    .ok()
                    .and_then(|t| t.parse::<f64>().ok())
                    .map(Json::Num)
                    .ok_or_else(|| "invalid JSON value".to_string())
            }
        }
    }
}
"""

HARNESS = r"""// Generated by Repo2Prod to record how the original functions behave. Deleted afterwards.
#![allow(unused_imports, clippy::all)]
use std::panic;

__TO_JSON__

fn r2p_case<F: Fn() -> Result<Option<String>, String> + panic::RefUnwindSafe>(i: usize, f: F) -> String {
    let first = panic::catch_unwind(|| f());
    match first {
        Ok(Ok(Some(json))) => {
            let second = panic::catch_unwind(|| f());
            let same = matches!(second, Ok(Ok(Some(ref again))) if *again == json);
            format!(
                "{{\"i\":{},\"ok\":true,\"result\":{},\"raw\":{},\"deterministic\":{}}}",
                i,
                json,
                r2p_quote(&json),
                same
            )
        }
        Ok(Ok(None)) => format!(
            "{{\"i\":{},\"ok\":false,\"crashed\":true,\"error\":\"Unrecordable\",\"message\":\"result is not JSON-friendly\"}}",
            i
        ),
        Ok(Err(message)) => format!(
            "{{\"i\":{},\"ok\":false,\"error\":\"Err\",\"message\":{}}}",
            i,
            r2p_quote(&message.chars().take(200).collect::<String>())
        ),
        Err(_) => format!(
            "{{\"i\":{},\"ok\":false,\"error\":\"panic\",\"message\":\"the function panicked\"}}",
            i
        ),
    }
}

fn main() {
    panic::set_hook(Box::new(|_| {}));
    let mut out: Vec<String> = Vec::new();
__CALLS__
    std::fs::write(".r2p/golden.json", format!("[{}]", out.join(","))).expect("write golden.json");
    println!("recorded {} calls", out.len());
}
"""

SERVICE = r"""//! HTTP service generated by Repo2Prod. Standard library only, no dependencies.
//! Each `POST /run/<function>` route calls one function from the original crate with the JSON
//! body as its arguments; `GET /health` is the liveness check. The port comes from $PORT.
#![allow(clippy::all)]

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::panic;

__TO_JSON__
__FROM_JSON__

const MAX_BODY: usize = 1_000_000;

fn field<'a>(body: &'a Json, name: &str) -> Result<&'a Json, String> {
    body.get(name).ok_or_else(|| format!("missing field: {}", name))
}

/// Routes one request: (status, JSON body). Public so the tests below can call it directly.
pub fn handle(method: &str, path: &str, body: &str) -> (u16, String) {
    if path == "/health" {
        return (200, "{\"status\":\"ok\"}".to_string());
    }
    let route: Option<fn(&Json) -> Result<Option<String>, String>> = match path {
__ROUTES__
        _ => None,
    };
    let Some(route) = route else {
        return (404, "{\"error\":\"not found\"}".to_string());
    };
    if method != "POST" {
        return (405, "{\"error\":\"use POST with a JSON body\"}".to_string());
    }
    let parsed = match Json::parse(if body.trim().is_empty() { "{}" } else { body }) {
        Ok(value @ Json::Obj(_)) => value,
        _ => return (400, "{\"error\":\"the body must be a JSON object\"}".to_string()),
    };
    match panic::catch_unwind(|| route(&parsed)) {
        Ok(Ok(Some(json))) => (200, format!("{{\"result\":{}}}", json)),
        Ok(Ok(None)) => (500, "{\"error\":\"the result is not JSON-friendly\"}".to_string()),
        Ok(Err(message)) => (400, format!("{{\"error\":{}}}", r2p_quote(&message))),
        Err(_) => (400, "{\"error\":\"the function panicked\"}".to_string()),
    }
}

fn serve(mut stream: TcpStream) {
    let mut reader = BufReader::new(match stream.try_clone() {
        Ok(s) => s,
        Err(_) => return,
    });
    let mut request_line = String::new();
    if reader.read_line(&mut request_line).is_err() {
        return;
    }
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("").to_string();
    let path = parts.next().unwrap_or("/").split('?').next().unwrap_or("/").to_string();
    let mut length = 0usize;
    loop {
        let mut line = String::new();
        if reader.read_line(&mut line).is_err() || line == "\r\n" || line.is_empty() {
            break;
        }
        if let Some((name, value)) = line.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                length = value.trim().parse().unwrap_or(0);
            }
        }
    }
    let (status, body) = if length > MAX_BODY {
        (413, "{\"error\":\"body too large\"}".to_string())
    } else {
        let mut raw = vec![0u8; length];
        if reader.read_exact(&mut raw).is_err() {
            return;
        }
        handle(&method, &path, &String::from_utf8_lossy(&raw))
    };
    let reason = match status {
        200 => "OK",
        400 => "Bad Request",
        404 => "Not Found",
        405 => "Method Not Allowed",
        413 => "Payload Too Large",
        _ => "Internal Server Error",
    };
    let _ = write!(
        stream,
        "HTTP/1.1 {} {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        status,
        reason,
        body.len(),
        body
    );
}

fn main() {
    panic::set_hook(Box::new(|_| {}));
    let port = std::env::var("PORT").unwrap_or_else(|_| "8080".to_string());
    let host = std::env::var("HOST").unwrap_or_else(|_| "0.0.0.0".to_string());
    let listener = TcpListener::bind(format!("{}:{}", host, port)).expect("bind the port");
    println!("listening on http://localhost:{}", port);
    for stream in listener.incoming().flatten() {
        std::thread::spawn(move || serve(stream));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn health() {
        let (status, body) = handle("GET", "/health", "");
        assert_eq!(status, 200);
        assert_eq!(body, "{\"status\":\"ok\"}");
    }

    #[test]
    fn unknown_route() {
        assert_eq!(handle("POST", "/run/does-not-exist", "{}").0, 404);
    }
__API_TESTS__
}
"""
