"""ARTIN 0.5 standard modules. All public values use ARTIN's existing types."""
import base64
import binascii
import csv
import datetime as dt
import io
import http.client
import json
import math
import re
import socket
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from pathlib import Path

MAX_BYTES = 16 * 1024 * 1024
DEFAULT_BYTES = 2 * 1024 * 1024
DEFAULT_ROWS = 10000


def text(value):
    if not isinstance(value, str):
        raise ValueError("expected text")
    return value


def integer(value):
    if type(value) is not int:
        raise ValueError("expected an integer")
    return value


def number(value):
    if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
        raise ValueError("expected a finite number")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError("expected true or false")
    return value


def array(value):
    if not isinstance(value, list):
        raise ValueError("expected a list")
    return value


def mapping(value):
    if not isinstance(value, dict):
        raise ValueError("expected a dictionary")
    return value


def bounded_integer(value, low, high, label):
    value = integer(value)
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def timeout_value(value):
    result = number(value)
    if not 0 < result <= 120:
        raise ValueError("timeout must be greater than zero and at most 120 seconds")
    return result


def byte_limit(value):
    return bounded_integer(value, 1, MAX_BYTES, "max_bytes")


def read_limited(stream, limit):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"response exceeded max_bytes ({limit})")
    return data


def bytes64(data):
    return base64.b64encode(data).decode("ascii")


def from64(value):
    try:
        return base64.b64decode(text(value), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("invalid base64 text") from exc


def origin(url):
    parsed = urllib.parse.urlsplit(text(url))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL must use http or https and include a host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL credentials are not supported; use headers")
    if parsed.fragment:
        raise ValueError("URL fragments are not sent in HTTP requests")
    return (parsed.scheme, parsed.hostname.lower(), parsed.port or (443 if parsed.scheme == "https" else 80))


class RedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, enabled, initial_url):
        self.enabled = enabled
        self.initial_origin = origin(initial_url)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.enabled:
            return None
        try:
            same_origin = origin(newurl) == self.initial_origin
        except ValueError:
            fp.close()
            raise
        if not same_origin:
            fp.close()
            raise ValueError("cross-origin HTTP redirect refused")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_request(method, url, options=None):
    method = text(method).upper()
    url = text(url)
    origin(url)
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
        raise ValueError("unsupported HTTP method")
    options = {} if options is None else mapping(options)
    unknown = set(options) - {"headers", "body", "json", "timeout", "max_bytes", "redirects"}
    if unknown:
        raise ValueError(f"unknown HTTP option {next(iter(sorted(unknown)))!r}")
    timeout = timeout_value(options.get("timeout", 10))
    limit = byte_limit(options.get("max_bytes", DEFAULT_BYTES))
    redirects = boolean(options.get("redirects", False))
    headers = dict(mapping(options.get("headers", {})))
    for k, v in headers.items():
        if not isinstance(k, str) or not isinstance(v, str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k) or any(ord(c) < 32 and c != "\t" or ord(c) == 127 for c in v):
            raise ValueError("HTTP header names and values must be valid text")
    lower = {k.lower() for k in headers}
    if "host" in lower or "content-length" in lower or "transfer-encoding" in lower:
        raise ValueError("Host, Content-Length and Transfer-Encoding are managed by the HTTP client")
    if "user-agent" not in lower:
        headers["User-Agent"] = "ARTIN/0.5"
    if "accept-encoding" not in lower:
        headers["Accept-Encoding"] = "identity"
    if "body" in options and "json" in options:
        raise ValueError("choose either HTTP body or json")
    data = None
    if "body" in options:
        data = text(options["body"]).encode("utf-8")
    elif "json" in options:
        data = json.dumps(options["json"], ensure_ascii=False, allow_nan=False).encode("utf-8")
        if "content-type" not in lower:
            headers["Content-Type"] = "application/json;charset=utf-8"
    if data is not None and len(data) > MAX_BYTES:
        raise ValueError("HTTP request body exceeds 16 MiB")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(RedirectHandler(redirects, url))
    try:
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            # Valid HTTP error responses retain their status, headers and body.
            response = exc
        with closing(response):
            body = read_limited(response, limit)
            status = response.getcode()
            encoding = response.headers.get_content_charset() or "utf-8"
            try:
                decoded = body.decode(encoding, errors="replace")
            except LookupError:
                decoded = body.decode("utf-8", errors="replace")
            items = [[key.lower(), val] for key, val in response.headers.items()]
            result_headers = {}
            for key, val in items:
                result_headers[key] = val
            return {"status": status, "ok": 200 <= status < 300, "url": response.geturl(),
                    "headers": result_headers, "header_items": items,
                    "body": decoded, "body_base64": bytes64(body)}
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        raise ValueError(f"HTTP request failed: {exc}") from None


def http_get(url, options=None):
    return http_request("GET", url, options)


def http_post(url, body, options=None):
    opts = dict(mapping(options)) if options is not None else {}
    opts["body"] = text(body)
    return http_request("POST", url, opts)


def resolve_host(host):
    host = text(host)
    try:
        return sorted({item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)})
    except OSError as exc:
        raise ValueError(f"DNS lookup failed: {exc}") from None


def tcp_exchange(host, port, message, options=None):
    host, port = text(host), bounded_integer(port, 1, 65535, "port")
    data = text(message).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError("TCP request exceeds 16 MiB")
    options = {} if options is None else mapping(options)
    if set(options) - {"timeout", "max_bytes"}:
        raise ValueError("unknown TCP option")
    timeout = timeout_value(options.get("timeout", 10))
    limit = byte_limit(options.get("max_bytes", DEFAULT_BYTES))
    deadline = time.monotonic() + timeout
    def remaining():
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("TCP exchange timed out")
        return left
    try:
        with socket.create_connection((host, port), timeout=remaining()) as conn:
            conn.settimeout(remaining())
            conn.sendall(data)
            conn.shutdown(socket.SHUT_WR)
            chunks, size = [], 0
            while True:
                conn.settimeout(remaining())
                chunk = conn.recv(min(65536, limit + 1 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError(f"TCP response exceeded max_bytes ({limit})")
                chunks.append(chunk)
        raw = b"".join(chunks)
        return {"body": raw.decode("utf-8", errors="replace"), "body_base64": bytes64(raw)}
    except OSError as exc:
        raise ValueError(f"TCP exchange failed: {exc}") from None


def pattern(source, flags=""):
    flags = text(flags)
    mask = 0
    supported = {"i": re.I, "m": re.M, "s": re.S, "x": re.X}
    for flag in flags:
        if flag not in supported:
            raise ValueError(f"unknown regex flag {flag!r}")
        mask |= supported[flag]
    try:
        return re.compile(text(source), mask)
    except re.error as exc:
        raise ValueError(f"invalid regular expression: {exc}") from None


def match_record(match):
    if match is None:
        return None
    return {"match": match.group(), "start": match.start(), "end": match.end(),
            "groups": list(match.groups()), "named": match.groupdict()}


def regex_replace(source, value, replacement, flags=""):
    try:
        return pattern(source, flags).sub(text(replacement), text(value))
    except re.error as exc:
        raise ValueError(f"invalid regular expression replacement: {exc}") from None


def delimiter(value):
    value = text(value)
    if len(value) != 1 or value in ('\r', '\n', '"'):
        raise ValueError("CSV delimiter must be one non-newline character other than a quote")
    return value


def csv_rows(value, sep=","):
    try:
        return list(csv.reader(io.StringIO(text(value), newline=""), delimiter=delimiter(sep), strict=True))
    except csv.Error as exc:
        raise ValueError(f"CSV parse error: {exc}") from None


def csv_cell(value):
    if value is None:
        return ""
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, str) or type(value) in (int, float):
        return str(value)
    raise ValueError("CSV cells must contain text, numbers, booleans or null")


def csv_stringify(rows, sep=","):
    result = io.StringIO(newline="")
    try:
        writer = csv.writer(result, delimiter=delimiter(sep), lineterminator="\r\n")
        for row in array(rows):
            writer.writerow([csv_cell(cell) for cell in array(row)])
    except csv.Error as exc:
        raise ValueError(f"CSV write error: {exc}") from None
    return result.getvalue()


def unique_columns(columns):
    columns = [text(column) for column in array(columns)]
    if not columns or any(not column for column in columns) or len(set(columns)) != len(columns):
        raise ValueError("CSV column names must be nonempty and unique")
    return columns


def csv_records(value, sep=","):
    rows = csv_rows(value, sep)
    if not rows:
        return []
    names = unique_columns(rows[0])
    result = []
    for index, row in enumerate(rows[1:], 2):
        if len(row) != len(names):
            raise ValueError(f"CSV record {index} has {len(row)} cells; expected {len(names)}")
        result.append(dict(zip(names, row)))
    return result


def csv_record_text(records, columns=None, sep=","):
    records = array(records)
    if columns is None:
        if not records:
            return ""
        columns = list(mapping(records[0]))
    columns = unique_columns(columns)
    result = [columns]
    wanted = set(columns)
    for index, record in enumerate(records, 1):
        record = mapping(record)
        if set(record) != wanted:
            raise ValueError(f"CSV record {index} keys do not match columns")
        result.append([record[key] for key in columns])
    return csv_stringify(result, sep)


def read_text(path):
    with Path(text(path)).open("r", encoding="utf-8-sig", newline="") as source:
        return source.read()


def write_text(path, value):
    with Path(text(path)).open("w", encoding="utf-8", newline="") as target:
        target.write(text(value))
    return None


def append_text(path, value):
    with Path(text(path)).open("a", encoding="utf-8", newline="") as out:
        out.write(text(value))
    return None


def json_parse(value):
    def finite(raw):
        result = float(raw)
        if not math.isfinite(result):
            raise ValueError("nonfinite JSON number")
        return result

    def reject(raw):
        raise ValueError(f"invalid JSON number {raw}")
    return json.loads(text(value), parse_constant=reject, parse_float=finite)


def json_text(value, pretty=False):
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      indent=2 if boolean(pretty) else None)


def date_value(value):
    value = text(value)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("date must use YYYY-MM-DD")
    return dt.date.fromisoformat(value)


def instant(value):
    value = text(value)
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def utc_now():
    return dt.datetime.now(dt.timezone.utc)


def time_from_unix(epoch):
    initial = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
    return (initial + dt.timedelta(seconds=number(epoch))).isoformat()


def time_parts(value):
    parsed = instant(value)
    return {"year": parsed.year, "month": parsed.month, "day": parsed.day,
            "hour": parsed.hour, "minute": parsed.minute, "second": parsed.second,
            "microsecond": parsed.microsecond, "weekday": parsed.isoweekday()}


def date_parts(value):
    parsed = date_value(value)
    return {"year": parsed.year, "month": parsed.month, "day": parsed.day,
            "weekday": parsed.isoweekday()}


def sql_parameters(values):
    if values is None:
        return ()
    def scalar(value):
        if value is None or isinstance(value, str) or type(value) in (bool, int, float):
            return value
        raise ValueError("SQL parameters must be text, numbers, booleans or null")
    if isinstance(values, list):
        return tuple(scalar(value) for value in values)
    if isinstance(values, dict):
        return {text(key): scalar(value) for key, value in values.items()}
    raise ValueError("SQL parameters must be a list or dictionary")


def sql_value(value):
    if isinstance(value, bytes):
        return {"base64": bytes64(value)}
    return value


def select_rows(cursor, max_rows):
    if cursor.description is None:
        return []
    columns = [entry[0] for entry in cursor.description]
    if len(columns) != len(set(columns)):
        raise ValueError("SQL result columns must have unique names; use column aliases")
    rows = cursor.fetchmany(max_rows + 1)
    if len(rows) > max_rows:
        raise ValueError(f"SQL result exceeded max_rows ({max_rows}); use LIMIT")
    return [dict(zip(columns, (sql_value(value) for value in row))) for row in rows]


def sql_result(connection, sql, params, limit):
    cursor = connection.execute(text(sql), sql_parameters(params))
    rows = select_rows(cursor, limit)
    return {"rows_affected": cursor.rowcount, "last_insert_id": cursor.lastrowid,
            "rows": rows}


def database_connection(path, readonly=False):
    path = text(path)
    if readonly:
        if path == ":memory:":
            raise ValueError("read-only query requires a file-backed database")
        connection = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    else:
        connection = sqlite3.connect(path, timeout=5)
    try:
        deadline = time.monotonic() + 30
        connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        connection.execute("PRAGMA foreign_keys = ON")
    except BaseException:
        connection.close()
        raise
    return connection


# SQLite authorizer operation codes are stable, but older Python versions
# do not export every name (notably SQLITE_SAVEPOINT).
SQL_TRANSACTION_ACTIONS = frozenset(
    getattr(sqlite3, name, code) for name, code in (
        ("SQLITE_TRANSACTION", 22), ("SQLITE_SAVEPOINT", 32),
        ("SQLITE_ATTACH", 24), ("SQLITE_DETACH", 25)
    )
)


def forbid_transaction_control(action, *_):
    return sqlite3.SQLITE_DENY if action in SQL_TRANSACTION_ACTIONS else sqlite3.SQLITE_OK


def allow_transaction_control(*_):
    return sqlite3.SQLITE_OK


def sql_atomic(path, operation):
    try:
        with closing(database_connection(path)) as connection:
            connection.execute("BEGIN")
            connection.set_authorizer(forbid_transaction_control)
            try:
                result = operation(connection)
            except BaseException:
                connection.set_authorizer(allow_transaction_control)
                connection.rollback()
                raise
            connection.set_authorizer(allow_transaction_control)
            connection.commit()
            return result
    except sqlite3.Error as exc:
        raise ValueError(f"SQLite error: {exc}") from None


def db_execute(path, sql, params=None, max_rows=DEFAULT_ROWS):
    limit = bounded_integer(max_rows, 1, 100000, "max_rows")
    return sql_atomic(path, lambda connection: sql_result(connection, sql, params, limit))


def db_query(path, sql, params=None, max_rows=DEFAULT_ROWS):
    limit = bounded_integer(max_rows, 1, 100000, "max_rows")
    try:
        with closing(database_connection(path, readonly=True)) as connection:
            connection.set_authorizer(forbid_transaction_control)
            cursor = connection.execute(text(sql), sql_parameters(params))
            if cursor.description is None:
                raise ValueError("query expects a statement that returns rows")
            return select_rows(cursor, limit)
    except sqlite3.Error as exc:
        raise ValueError(f"SQLite error: {exc}") from None


def db_transaction(path, statements, max_rows=DEFAULT_ROWS):
    limit = bounded_integer(max_rows, 1, 100000, "max_rows")
    statements = array(statements)
    prepared = []
    for entry in statements:
        entry = mapping(entry)
        if "sql" not in entry or set(entry) - {"sql", "params"}:
            raise ValueError("transaction entries require sql and optional params")
        prepared.append((text(entry["sql"]), sql_parameters(entry.get("params"))))
    def execute(connection):
        results = []
        for sql, params in prepared:
            cursor = connection.execute(sql, params)
            rows = select_rows(cursor, limit)
            results.append({"rows_affected": cursor.rowcount, "last_insert_id": cursor.lastrowid,
                            "rows": rows})
        return results
    return sql_atomic(path, execute)


def extended_modules():
    return {
        "http": {"request": http_request, "get": http_get, "post": http_post},
        "net": {"resolve": resolve_host, "exchange": tcp_exchange},
        "regex": {
            "search": lambda regex, value, flags="": match_record(pattern(regex, flags).search(text(value))),
            "match": lambda regex, value, flags="": match_record(pattern(regex, flags).fullmatch(text(value))),
            "find_all": lambda regex, value, flags="": [m.group() for m in pattern(regex, flags).finditer(text(value))],
            "split": lambda regex, value, flags="": pattern(regex, flags).split(text(value)),
            "replace": regex_replace,
        },
        "csv": {
            "parse": csv_rows, "stringify": csv_stringify, "records": csv_records,
            "stringify_records": csv_record_text,
            "read": lambda path, sep=",": csv_rows(read_text(path), sep),
            "write": lambda path, rows, sep=",": write_text(path, csv_stringify(rows, sep)),
            "read_records": lambda path, sep=",": csv_records(read_text(path), sep),
            "write_records": lambda path, records, columns=None, sep=",": write_text(path, csv_record_text(records, columns, sep)),
        },
        "json": {
            "parse": json_parse, "stringify": json_text,
            "read": lambda path: json_parse(read_text(path)),
            "write": lambda path, value, pretty=False: write_text(path, json_text(value, pretty)),
        },
        "time": {
            "utc": lambda: utc_now().isoformat(), "unix": lambda: utc_now().timestamp(),
            "parse": lambda value: instant(value).isoformat(),
            "timestamp": lambda value: instant(value).timestamp(),
            "from_unix": time_from_unix,
            "add": lambda value, seconds: (instant(value) + dt.timedelta(seconds=number(seconds))).isoformat(),
            "diff": lambda a, b: (instant(a) - instant(b)).total_seconds(),
            "format": lambda value, fmt: instant(value).strftime(text(fmt)),
            "parts": time_parts,
        },
        "date": {
            "today": lambda: utc_now().date().isoformat(),
            "parse": lambda value: date_value(value).isoformat(),
            "add_days": lambda value, days: (date_value(value) + dt.timedelta(days=integer(days))).isoformat(),
            "diff": lambda a, b: (date_value(a) - date_value(b)).days,
            "format": lambda value, fmt: date_value(value).strftime(text(fmt)),
            "parts": date_parts,
        },
        "db": {"execute": db_execute, "query": db_query, "transaction": db_transaction},
        "fs": {"read": read_text, "write": write_text, "append": append_text,
               "exists": lambda path: Path(text(path)).exists(),
               "is_file": lambda path: Path(text(path)).is_file(),
               "is_dir": lambda path: Path(text(path)).is_dir(),
               "list": lambda path: sorted(item.name for item in Path(text(path)).iterdir())},
        "encoding": {
            "base64_encode": lambda value: bytes64(text(value).encode("utf-8")),
            "base64_decode": lambda value: from64(value).decode("utf-8"),
            "url_encode": lambda value: urllib.parse.quote(text(value), safe=""),
            "url_decode": lambda value: urllib.parse.unquote(text(value), errors="strict"),
        },
    }
