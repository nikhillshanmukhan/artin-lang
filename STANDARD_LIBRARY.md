# ARTIN standard library

ARTIN v0.8.0 includes 16 standard modules implemented using the Python standard library. The finished Windows executable bundles these modules. User-defined modules and local packages continue to work.

Import with an alias:

```text
import "std:csv" as csv
rows = csv.records("name,score\nAda,85")
show rows
```

## Existing modules

| Module | Main exports |
| --- | --- |
| std:math | pi, e, sqrt, pow, floor, ceil, sin, cos, log |
| std:stats | sum, mean, median, min, max (numeric lists) |
| std:random | integer(min, max), choice(list), decimal() |
| std:path | join(a,b), name(path), exists(path), is_file(path) |

## HTTP client — std:http

```text
import "std:http" as http
import "std:json" as json
response = http.get("https://example.com", {"timeout": 10})
show response["status"]
show response["body"]
```

- `get(url, options = null)`
- `post(url, body, options = null)` (UTF-8 text body)
- `request(method, url, options = null)` supports GET, POST, PUT, PATCH, DELETE, HEAD and OPTIONS.

Options are a dictionary:

| Key | Default | Description |
| --- | --- | --- |
| headers | {} | Text header names and values |
| body | omitted | UTF-8 text request body |
| json | omitted | JSON-serializable request value, mutually exclusive with body |
| timeout | 10 | Socket timeout in seconds, greater than 0 and at most 120 |
| max_bytes | 2097152 | Response size limit, 1 to 16777216 bytes |
| redirects | false | Optional same-origin redirect following |

The response is a dictionary containing status, ok, url, headers, header_items, body and body_base64. The body is decoded using the declared character encoding or UTF-8 with replacement for invalid sequences. body_base64 preserves the raw received bytes. Header keys are lowercase; header_items preserves repeated fields. HTTP 4xx and 5xx responses are returned normally, so check status or ok. Transport errors raise ARTIN runtime errors.

TLS uses Python's normal certificate verification. Only HTTP and HTTPS URLs are accepted. Embedded URL credentials are rejected. Redirects are disabled by default; if enabled they must stay on the same scheme, host and port. The HTTP client manages Host, Content-Length and Transfer-Encoding. Its timeout is a socket timeout, not a total application deadline. The client uses the host's normal proxy configuration.

## Networking — std:net

- `resolve(host)` returns a sorted list of resolved IPv4/IPv6 address strings.
- `exchange(host, port, message, options = null)` opens a plain TCP connection, sends UTF-8 text, closes the write half and reads until the peer closes the connection. Returns body and body_base64. Options support timeout and max_bytes using the HTTP module bounds. This API is not a TLS client or a long-lived socket interface. DNS resolution is controlled by the host resolver.

## SQLite — std:db

```text
import "std:db" as db

db.execute("app.db", "CREATE TABLE IF NOT EXISTS users (name TEXT, score INTEGER)")
db.execute("app.db", "INSERT INTO users VALUES (?, ?)", ["Ada", 85])
rows = db.query("app.db", "SELECT name, score FROM users WHERE score >= ?", [80])
show rows
```

| Function | Returns |
| --- | --- |
| execute(path, sql, params = null, max_rows = 10000) | Dictionary with rows_affected, last_insert_id and rows |
| query(path, sql, params = null, max_rows = 10000) | List of dictionaries from a read-only file-backed database |
| transaction(path, statements, max_rows = 10000) | List of execution results, with all statements committed atomically or rolled back on failure |

params is a list for positional placeholders or a dictionary for named placeholders. Use placeholders for values instead of concatenating untrusted data into SQL. Parameters support text, integer, decimal, boolean and null; SQLite represents booleans as integers.

A transaction takes a list of dictionaries with sql and optional params. Example:

```text
result = db.transaction(":memory:", [{"sql": "CREATE TABLE t(x)"}, {"sql": "INSERT INTO t VALUES (?)", "params": [42]}, {"sql": "SELECT x FROM t"}])
show result[2]["rows"][0]["x"]
```

Each call opens and closes its own connection. A file-backed path persists between calls; `:memory:` is useful within one transaction. Query requires unique column names (use SQL aliases). Binary BLOB fields return a dictionary containing base64 text. max_rows limits each returned result set (1–100000). SQLite foreign keys are enabled. Explicit transaction-control and database attachment statements are rejected so ARTIN can manage atomic transactions. Long-running statements are interrupted by a SQLite progress handler after approximately 30 seconds, and lock waits are limited to five seconds. This release supports SQLite only.

## Regular expressions — std:regex

- `search(pattern, text, flags = "")` — find first match.
- `match(pattern, text, flags = "")` — require a full-string match.
- `find_all(pattern, text, flags = "")` — list of full matching substrings.
- `split(pattern, text, flags = "")` — split text using the pattern. Capturing groups can appear in the result.
- `replace(pattern, text, replacement, flags = "")` — replace all matches.

Search and match return null for no match or a dictionary with match, start, end (zero-based, exclusive end), groups and named captures. Supported flags: i (ignore case), m (multiline), s (dot matches newline), x (verbose). Regex syntax follows Python's regular expression engine. Complex patterns can take significant time; use trusted patterns.

## CSV — std:csv

| Function | Returns |
| --- | --- |
| parse(text, delimiter = ",") | List of text rows |
| stringify(rows, delimiter = ",") | CSV text |
| records(text, delimiter = ",") | List of dictionaries using first row as header |
| stringify_records(records, columns = null, delimiter = ",") | CSV text with header |
| read(path, delimiter = ",") | Rows read from UTF-8 CSV |
| write(path, rows, delimiter = ",") | null |
| read_records(path, delimiter = ",") | Records read from UTF-8 CSV |
| write_records(path, records, columns = null, delimiter = ",") | null |

Headers must be nonempty and unique. Records must match the selected columns. CSV values are read as text; use int or num to convert numeric fields. Writers quote fields correctly and generate CRLF line endings. Text, numbers, booleans and null are supported; null becomes an empty cell. CSV content, including text starting with spreadsheet formula characters, is preserved unchanged. Use care when opening untrusted data in spreadsheet software. File writes replace previous contents.

## JSON — std:json

- `parse(text)` decodes JSON to ARTIN lists, dictionaries, numbers, booleans, text and null.
- `stringify(value, pretty = false)` encodes JSON. Set pretty true for two-space indentation.
- `read(path)` reads UTF-8 JSON.
- `write(path, value, pretty = false)` writes UTF-8 JSON and returns null.

Nonfinite numbers and non-JSON values (such as functions or ARTIN objects) are rejected. Existing JSON programs remain compatible.

## UTC time — std:time

- `utc()` current UTC ISO timestamp.
- `unix()` current Unix timestamp in seconds.
- `parse(iso)` normalize an ISO timestamp to UTC.
- `timestamp(iso)` convert to Unix seconds.
- `from_unix(seconds)` convert Unix seconds to UTC ISO text.
- `add(iso, seconds)` add seconds.
- `diff(a, b)` return a minus b in seconds.
- `format(iso, pattern)` format UTC using strftime directives.
- `parts(iso)` UTC year, month, day, hour, minute, second, microsecond and weekday.

Inputs accept ISO dates/times with an explicit UTC offset or Z; naive input is treated as UTC. Output is UTC. Weekdays are ISO Monday=1 through Sunday=7. Some strftime directives depend on the platform.

## Dates — std:date

- `today()` current UTC calendar date.
- `parse(date)` validate YYYY-MM-DD.
- `add_days(date, days)` add integer days, including negative values.
- `diff(a, b)` return a minus b in days.
- `format(date, pattern)` format using strftime.
- `parts(date)` return year, month, day and ISO weekday.

## Files — std:fs

read(path), write(path, text), append(path, text), exists(path), is_file(path), is_dir(path), and list(path). Text reads use UTF-8 (with optional BOM). Text writes preserve newline sequences. list returns sorted child names. File paths are relative to the working directory unless absolute. write replaces an existing file; append adds to its end.

## Encoding — std:encoding

base64_encode(text), base64_decode(text), url_encode(text), url_decode(text). Base64 functions convert UTF-8 text; invalid encoded text raises an error. URL encoding uses percent encoding.

## Execution model and safety

ARTIN executes with the user's process permissions. There is no security sandbox. Only run trusted source programs and packages. Network, database, regex and filesystem operations may block, allocate memory, access local resources or change files even if the instruction budget is small. HTTP/TCP have explicit response limits and timeouts. The test suite uses real loopback endpoints, temporary files and local SQLite databases; it requires no external server.

## std:task — independent concurrent jobs

```text
import "std:task" as task
results = task.parallel(["show 6 * 7", "show 9 * 9"], 2, 1000)
show results[0]["output"][0]
```

- `parallel(sources, workers=4, steps=10000)` returns a list of dictionaries with `ok`, `output` (list of strings), and `error` (text or null), in source order.
- Up to 32 source strings, each at most 65,536 characters; 1–8 worker threads; 1–1,000,000 execution steps per job. The caller must have enough remaining steps for the combined requested budgets, which are reserved even if tasks finish early.
- Each source runs in a fresh VM with separate bindings, modules and output. An error affects only its job. Workers cannot use interactive input or launch nested parallel batches. Job output is capped at 4,096 messages and 65,536 characters.
- Tasks can overlap blocking I/O, but Python threads are not a guarantee of CPU parallelism. Files, databases, network connections and other process-wide resources remain shared. There is no security sandbox or hard wall-clock timeout. Run trusted sources only.

## std:runtime — execution and memory diagnostics

- `stats()` returns `steps_used`, `steps_remaining` and three process-wide `gc_counts` values from Python's garbage collector.
- `collect()` requests garbage collection and returns the reported number of unreachable objects. It can affect all runtimes within the process.
- The interpreter and VM use Python-managed memory, including reference counting and cycle collection on CPython. These diagnostics do not report bytes of RAM or provide a memory quota.
