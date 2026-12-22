import http.server
import json
from pathlib import Path
import socket
import socketserver
import tempfile
import threading
import unittest
from artin import ArtinError, run


def q(value):
    return json.dumps(str(value))


class StandardModuleTests(unittest.TestCase):
    def check(self, source, expected):
        for engine in ("tree","vm"):
            with self.subTest(engine=engine):
                output=[]
                run(source,output.append,engine=engine)
                self.assertEqual(output,expected)

    def rejects(self, source, regex):
        for engine in ("tree","vm"):
            with self.subTest(engine=engine):
                with self.assertRaisesRegex(ArtinError,regex):
                    run(source,engine=engine)

    def test_regex_search(self):
        self.check('import "std:regex" as r\nm = r.search("(?P<word>[a-z]+)", "123Hello", "i")\nshow m["match"]\nshow m["start"]\nshow m["named"]["word"]',["Hello","3","Hello"])

    def test_regex_full_match(self):
        self.check('import "std:regex" as r\nshow r.match("[0-9]+", "12x")\nshow r.match("[0-9]+", "12")["match"]',["null","12"])

    def test_regex_split_replace_find(self):
        self.check('import "std:regex" as r\nshow r.split("[,;]", "a,b;c")\nshow r.replace("[0-9]+", "x7 y42", "#")\nshow r.find_all("[a-z]+", "ab12cd")', ['["a", "b", "c"]','x# y#','["ab", "cd"]'])

    def test_bad_regex(self):
        self.rejects('import "std:regex" as r\nshow r.search("[", "x")',"invalid regular expression")

    def test_regex_bad_flag(self):
        self.rejects('import "std:regex" as r\nshow r.search("x", "x", "z")',"unknown regex flag")

    def test_csv_roundtrip(self):
        self.check('import "std:csv" as c\nrows = [["name", "note"], ["Ada", "one,two"], ["Bob", "line1\\r\\nline2"]]\nshow c.parse(c.stringify(rows)) == rows',["true"])

    def test_csv_records(self):
        self.check('import "std:csv" as c\nrows = [{"name": "Ada", "score": 8}, {"name": "Bob", "score": 9}]\nresult = c.records(c.stringify_records(rows))\nshow result[0]["name"]\nshow result[1]["score"]',["Ada","9"])

    def test_csv_file_roundtrip(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/"data.csv"
                output=[]
                source='import "std:csv" as c\nrows = [["a", "x\\r\\ny"], ["b", "z"]]\nc.write('+q(path)+', rows)\nshow c.read('+q(path)+') == rows'
                run(source,output.append,engine=engine)
                self.assertEqual(output,["true"])
                self.assertIn(b'\r\n',path.read_bytes())
                self.assertNotIn(b'\r\r\n',path.read_bytes())

    def test_csv_invalid_width(self):
        self.rejects('import "std:csv" as c\nshow c.records("a,b\\nx")',"expected 2")

    def test_csv_duplicate_column(self):
        self.rejects('import "std:csv" as c\nshow c.records("a,a\\nx,y")',"nonempty and unique")

    def test_csv_invalid_quoting(self):
        self.rejects('import "std:csv" as c\nshow c.parse("\\"unterminated")',"CSV parse error")

    def test_json_expanded(self):
        self.check('import "std:json" as j\nvalue = {"a": [1, true]}\nshow j.parse(j.stringify(value, true)) == value',["true"])

    def test_json_file_and_fs(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"data.json"
                t=Path(tmp)/"note.txt"
                out=[]
                code='import "std:json" as j\nimport "std:fs" as fs\nj.write('+q(p)+', {"value": 5}, true)\nshow j.read('+q(p)+')["value"]\nfs.write('+q(t)+', "first")\nfs.append('+q(t)+', " second")\nshow fs.read('+q(t)+')\nshow fs.is_file('+q(p)+')'
                run(code,out.append,engine=engine)
                self.assertEqual(out,["5","first second","true"])

    def test_date_leap_year(self):
        self.check('import "std:date" as d\nshow d.add_days("2024-02-28", 1)\nshow d.diff("2024-03-01", "2024-02-28")\nshow d.parts("2024-01-01")["weekday"]',["2024-02-29","2","1"])

    def test_invalid_date(self):
        self.rejects('import "std:date" as d\nshow d.parse("2023-02-29")',"day is out of range")

    def test_time_timezone(self):
        self.check('import "std:time" as t\nshow t.parse("2025-01-01T05:30:00+05:30")\nshow t.timestamp("1970-01-01T00:00:00Z")\nshow t.from_unix(0)\nshow t.from_unix(-1)\nshow t.diff("2025-01-01T00:01:00Z", "2025-01-01T00:00:00Z")',["2025-01-01T00:00:00+00:00","0.0","1970-01-01T00:00:00+00:00","1969-12-31T23:59:59+00:00","60.0"])

    def test_time_add_parts(self):
        self.check('import "std:time" as t\nshow t.add("2025-01-01T00:00:00", 60)\nshow t.parts("2025-01-01T12:30:00Z")["minute"]',["2025-01-01T00:01:00+00:00","30"])

    def test_encoding_module(self):
        self.check('import "std:encoding" as e\nshow e.base64_decode(e.base64_encode("Héllo"))\nshow e.url_decode(e.url_encode("a b&c"))',["Héllo","a b&c"])

    def test_bad_base64(self):
        self.rejects('import "std:encoding" as e\nshow e.base64_decode("%%")',"invalid base64")

    def test_db_parameterized_query(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=q(Path(tmp)/"items.db")
                out=[]
                code='import "std:db" as db\ndb.execute('+path+', "CREATE TABLE t (name TEXT, score INTEGER)")\ndb.execute('+path+', "INSERT INTO t VALUES (?, ?)", ["Ada", 7])\ndb.execute('+path+', "INSERT INTO t VALUES (:name, :score)", {"name": "Bob", "score": 9})\nrows = db.query('+path+', "SELECT name, score FROM t ORDER BY score DESC")\nshow rows[0]["name"]\nshow rows[1]["score"]'
                run(code,out.append,engine=engine)
                self.assertEqual(out,["Bob","7"])

    def test_db_transaction_rollback(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=q(Path(tmp)/"items.db")
                out=[]
                code='import "std:db" as db\ndb.execute('+path+', "CREATE TABLE t (id INTEGER PRIMARY KEY)")\ntry\ndb.transaction('+path+', [{"sql": "INSERT INTO t VALUES (?)", "params": [1]}, {"sql": "INSERT INTO t VALUES (?)", "params": [1]}])\ncatch err\nshow contains(err, "SQLite error")\nend\nshow db.query('+path+', "SELECT count(*) AS n FROM t")[0]["n"]'
                run(code,out.append,engine=engine)
                self.assertEqual(out,["true","0"])

    def test_db_transaction_results(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=q(Path(tmp)/"items.db")
                out=[]
                code='import "std:db" as db\nresult = db.transaction('+path+', [{"sql": "CREATE TABLE t(x)"}, {"sql": "INSERT INTO t VALUES (2)"}, {"sql": "SELECT x FROM t"}])\nshow result[2]["rows"][0]["x"]'
                run(code,out.append,engine=engine)
                self.assertEqual(out,["2"])

    def test_db_transaction_disallows_commit(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=q(Path(tmp)/"items.db")
                out=[]
                code='import "std:db" as db\ndb.execute('+path+', "CREATE TABLE t(x)")\ntry\ndb.transaction('+path+', [{"sql": "INSERT INTO t VALUES (1)"}, {"sql": "COMMIT"}])\ncatch err\nshow contains(err, "SQLite error")\nend\nshow db.query('+path+', "SELECT count(*) AS n FROM t")[0]["n"]'
                run(code,out.append,engine=engine)
                self.assertEqual(out,["true","0"])

    def test_db_readonly(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=q(Path(tmp)/"items.db")
                code='import "std:db" as db\ndb.execute('+path+', "CREATE TABLE t(x)")\ndb.query('+path+', "INSERT INTO t VALUES (1)")'
                with self.assertRaisesRegex(ArtinError,"SQLite error"):
                    run(code,engine=engine)

    def test_db_limit_and_binary(self):
        for engine in ("tree","vm"):
            with tempfile.TemporaryDirectory() as tmp:
                path=q(Path(tmp)/"items.db")
                out=[]
                code='import "std:db" as db\ndb.execute('+path+', "CREATE TABLE t(x)")\ndb.execute('+path+', "INSERT INTO t VALUES (1), (2)")\ntry\nshow db.query('+path+', "SELECT * FROM t", [], 1)\ncatch err\nshow contains(err, "max_rows")\nend\nshow db.query('+path+', "SELECT CAST(\'abc\' AS BLOB) AS blob")[0]["blob"]["base64"]'
                run(code,out.append,engine=engine)
                self.assertEqual(out,["true","YWJj"])

    def test_numeric_host_resolution(self):
        self.check('import "std:net" as n\nshow contains(n.resolve("127.0.0.1"), "127.0.0.1")',["true"])

    def test_http_bad_url(self):
        self.rejects('import "std:http" as h\nshow h.get("file:///tmp/example")',"URL must use http")

    def test_http_invalid_options(self):
        self.rejects('import "std:http" as h\nshow h.get("https://example.com", {"timeout": 0})',"timeout must")

    def test_http_host_header_disallowed(self):
        self.rejects('import "std:http" as h\nshow h.get("https://example.com", {"headers": {"Host": "invalid"}})',"managed by the HTTP client")


class TestHTTPHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        status, body, extra = 200, b'{"message":"hello"}', {}
        if self.path=="/missing":
            status, body=404,b"missing"
        elif self.path=="/redirect":
            status, body, extra=302,b"redirect",{"Location":"/hello"}
        elif self.path=="/cross":
            status, body, extra=302,b"redirect",{"Location":"https://example.invalid/"}
        elif self.path=="/large":
            body=b"x"*200
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        for k,v in extra.items():
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body=self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(201)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self,*args):
        pass


class EchoHandler(socketserver.BaseRequestHandler):
    def handle(self):
        data=[]
        while True:
            chunk=self.request.recv(4096)
            if not chunk:
                break
            data.append(chunk)
        self.request.sendall(b"echo:"+b"".join(data))


class LocalNetworkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.http=http.server.ThreadingHTTPServer(("127.0.0.1",0),TestHTTPHandler)
        except OSError as exc:
            raise unittest.SkipTest(f"loopback server unavailable: {exc}")
        cls.http_thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.http_thread.start()
        cls.url=f"http://127.0.0.1:{cls.http.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.http_thread.join(timeout=5)

    def check(self,source,expected):
        for engine in ("tree","vm"):
            output=[]
            run(source,output.append,engine=engine)
            self.assertEqual(output,expected)

    def test_real_http_get_and_json(self):
        self.check('import "std:http" as h\nimport "std:json" as j\nr = h.get('+q(self.url+'/hello')+')\nshow r["status"]\nshow r["ok"]\nshow j.parse(r["body"])["message"]',["200","true","hello"])

    def test_real_http_post(self):
        self.check('import "std:http" as h\nimport "std:json" as j\nr = h.request("POST", '+q(self.url+'/echo')+', {"json": {"n": 5}})\nshow r["status"]\nshow j.parse(r["body"])["n"]',["201","5"])

    def test_http_error_response(self):
        self.check('import "std:http" as h\nr = h.get('+q(self.url+'/missing')+')\nshow r["status"]\nshow r["ok"]\nshow r["body"]',["404","false","missing"])

    def test_http_redirects(self):
        self.check('import "std:http" as h\nshow h.get('+q(self.url+'/redirect')+')["status"]\nshow h.get('+q(self.url+'/redirect')+', {"redirects": true})["status"]',["302","200"])

    def test_http_cross_origin_denied(self):
        self.check('import "std:http" as h\ntry\nshow h.get('+q(self.url+'/cross')+', {"redirects": true})\ncatch err\nshow contains(err, "cross-origin")\nend',["true"])

    def test_http_body_limit(self):
        self.check('import "std:http" as h\ntry\nshow h.get('+q(self.url+'/large')+', {"max_bytes": 10})\ncatch err\nshow contains(err, "max_bytes")\nend',["true"])

    def test_tcp_exchange(self):
        try:
            server=socketserver.ThreadingTCPServer(("127.0.0.1",0),EchoHandler)
        except OSError as exc:
            self.skipTest(f"loopback server unavailable: {exc}")
        with server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                self.check(f'import "std:net" as n\nshow n.exchange("127.0.0.1", {server.server_address[1]}, "hello")["body"]',["echo:hello"])
            finally:
                server.shutdown();thread.join(timeout=5)


if __name__=="__main__":
    unittest.main()
