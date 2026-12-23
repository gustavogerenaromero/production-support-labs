#!/usr/bin/env python3
"""
Simulated CMS lab to practice production support.

It starts three small local services that behave like a CMS with a cache in front
(the design follows Adobe Experience Manager: author, publish and dispatcher):
  - Author      http://localhost:4502  (user admin / password admin, lab only)
  - Publish     http://localhost:4503
  - Dispatcher  http://localhost:8080  (cache + filters, this is "the live site")

Logs are written to ./logs (error.log, request.log, replication.log,
dispatcher.log, pipeline.log).

Usage:
  python cms_lab.py --scenario 0     # healthy, to explore
  python cms_lab.py --scenario 1..5  # one incident (see README.md)
  python cms_lab.py --scenario 6     # surprise incident

Standard library only, Python 3.8 or newer. This is not the real product: it is a
simulation of its behavior to practice troubleshooting.
"""
import argparse
import base64
import copy
import fnmatch
import json
import random
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parent
LOGS = BASE / "logs"
CONFIG = BASE / "config_repo.json"
AUTHOR_PORT, PUBLISH_PORT, DISPATCHER_PORT = 4502, 4503, 8080
LOCK = threading.RLock()
REQ_COUNTER = [0]

# --------------------------------------------------------------------------
# Log helpers
# --------------------------------------------------------------------------

def ts_aem():
    now = datetime.now()
    return now.strftime("%d.%m.%Y %H:%M:%S.") + "%03d" % (now.microsecond // 1000)


def ts_http():
    return datetime.now().astimezone().strftime("%d/%b/%Y:%H:%M:%S %z")


def write(name, line):
    with LOCK:
        with open(LOGS / (name + ".log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")


def log(name, level, logger, msg):
    write(name, "%s *%s* [%s] %s %s" % (ts_aem(), level, threading.current_thread().name, logger, msg))


# --------------------------------------------------------------------------
# Content and scenarios
# --------------------------------------------------------------------------

def base_pages():
    return {
        "/content/demo/us/en/home": {
            "template": "home",
            "title": "Demo Site - Home",
            "body": "Welcome to the demo site.",
        },
        "/content/demo/us/en/products/smartwatch": {
            "template": "product",
            "title": "SmartWatch Demo",
            "body": "Smart watch (fictional product for the lab).",
            "price": "usd 79",
        },
        "/content/demo/us/en/about": {
            "template": "about",
            "title": "About us",
            "body": "Our leadership team.",
        },
    }


DEFAULT_FILTERS = [
    {"type": "deny", "glob": "*"},
    {"type": "allow", "glob": "/content/*.html"},
    {"type": "allow", "glob": "/content/*.model.json"},
    {"type": "allow", "glob": "/content/dam/*"},
    {"type": "allow", "glob": "/etc.clientlibs/*"},
    {"type": "deny", "glob": "/content/*.infinity.json"},
]

TICKETS = {
    0: ("Healthy environment", "No incident. Explore author, publish and dispatcher, publish changes and read the logs."),
    1: ("INC0010231 - P2 - Stale content on the home page",
        "Marketing: 'One hour ago I changed the home title to \"New campaign 2027\" and published it. "
        "The live site (port 8080) still shows the old title.'"),
    2: ("INC0010245 - P2 - Published changes never go live",
        "Several authors: 'Since this morning we published changes on Home and About and they are not on the site. "
        "They are not on publish either.'"),
    3: ("INC0010257 - P3 - 404 on the mobile app JSON endpoint",
        "Mobile team: 'The app calls /content/demo/us/en/products/smartwatch.model.json on the site (8080) and gets a 404. "
        "Development says it works on publish (4503).'"),
    4: ("INC0010262 - P1 - Error 500 on the product page",
        "Monitoring: 5xx alert on /content/demo/us/en/products/smartwatch.html since the last marketing edit."),
    5: ("INC0010270 - P3 - About page is very slow",
        "Users: 'The About page takes several seconds to load, every time.'"),
}


def build_state(scenario):
    pages = base_pages()
    filters = copy.deepcopy(DEFAULT_FILTERS)
    indexes = ["teamMemberIndex"]
    state = {
        "scenario": scenario,
        "author": copy.deepcopy(pages),
        "publish": copy.deepcopy(pages),
        "published_at": {p: ts_aem() for p in pages},
        "queue": [],
        "next_id": 1,
        "flush_port": DISPATCHER_PORT,
        "cache": {},
    }
    if scenario == 1:
        state["flush_port"] = 8081  # flush agent with the wrong port
    if scenario == 3:
        filters = [f for f in filters if f["glob"] != "/content/*.model.json"]
    if scenario == 4:
        del state["author"]["/content/demo/us/en/products/smartwatch"]["price"]
        del state["publish"]["/content/demo/us/en/products/smartwatch"]["price"]
    if scenario == 5:
        indexes = []
    state["deployed"] = {"dispatcher_filters": filters, "oak_indexes": indexes}
    CONFIG.write_text(json.dumps(state["deployed"], indent=2), encoding="utf-8")
    return state


STATE = {}


def prepare_scenario():
    """Leave traces in the logs as if the incident had started earlier."""
    sc = STATE["scenario"]
    home = "/content/demo/us/en/home"
    if sc == 1:
        # The cache holds the old version of the home page
        old = render_html(home, STATE["publish"][home]).encode()
        STATE["cache"][home + ".html"] = (old, time.time() - 3600)
        for tier in ("author", "publish"):
            STATE[tier][home]["title"] = "New campaign 2027"
        log("replication", "INFO", "c.d.r.agent.publish", "Replication (ACTIVATE) of %s successful" % home)
        log("replication", "WARN", "c.d.r.agent.flush",
            "Flush agent 'dispatcher-flush': java.net.ConnectException: Connection refused (localhost:8081). "
            "Invalidation skipped for %s" % home)
    if sc == 2:
        STATE["queue"].append({"id": 1, "path": "/content/dam/demo/videos/campaign-4k.mp4",
                               "action": "ACTIVATE", "attempts": 3, "blocking": True})
        STATE["author"][home]["title"] = "Home updated by marketing"
        STATE["author"]["/content/demo/us/en/about"]["body"] = "New text about the leadership team."
        STATE["queue"].append({"id": 2, "path": home, "action": "ACTIVATE", "attempts": 0})
        STATE["queue"].append({"id": 3, "path": "/content/demo/us/en/about", "action": "ACTIVATE", "attempts": 0})
        STATE["next_id"] = 4
    if sc == 4:
        log("error", "INFO", "c.d.wcm.core.impl.PageManagerImpl",
            "Page modified /content/demo/us/en/products/smartwatch by user marketing-user (property removed: price)")
        log("replication", "INFO", "c.d.r.agent.publish",
            "Replication (ACTIVATE) of /content/demo/us/en/products/smartwatch successful")


# --------------------------------------------------------------------------
# Page rendering
# --------------------------------------------------------------------------

def render_html(path, page):
    parts = ["<html><head><title>%s</title></head><body>" % page["title"],
             "<h1>%s</h1><p>%s</p>" % (page["title"], page["body"])]
    if page["template"] == "product":
        try:
            price = page.get("price").upper()
        except AttributeError:
            raise NullPointer(path)
        parts.append("<div class='productTeaser'>Price: %s</div>" % price)
    parts.append("</body></html>")
    return "\n".join(parts)


class NullPointer(Exception):
    pass


def java_stack(path):
    return (
        "Error while rendering %s/jcr:content/root/productteaser\n"
        "java.lang.NullPointerException: Cannot invoke \"String.toUpperCase()\" because \"this.price\" is null\n"
        "\tat com.example.demo.core.models.ProductTeaserModel.getFormattedPrice(ProductTeaserModel.java:58)\n"
        "\tat com.example.demo.core.models.ProductTeaserModel.init(ProductTeaserModel.java:41)\n"
        "\tat org.apache.sling.models.impl.ModelAdapterFactory.createObject(ModelAdapterFactory.java:612)\n"
        "\tat org.apache.sling.scripting.sightly.impl.engine.runtime.RenderUnit.render(RenderUnit.java:52)\n"
        "\tat org.apache.sling.engine.impl.SlingRequestProcessorImpl.processRequest(SlingRequestProcessorImpl.java:174)"
        % path
    )


def split_path(raw):
    """/content/x/y.model.json -> (/content/x/y, 'model.json')"""
    last = raw.rsplit("/", 1)
    name = last[-1]
    if "." not in name:
        return raw, ""
    base, ext = name.split(".", 1)
    return (last[0] + "/" + base) if len(last) > 1 else base, ext


# --------------------------------------------------------------------------
# HTTP handlers
# --------------------------------------------------------------------------

class Base(BaseHTTPRequestHandler):
    server_version = "CMS-Lab"

    def log_message(self, *args):
        pass

    def handle(self):
        threading.current_thread().name = "%s-%d" % (self.server.tname, threading.get_ident() % 1000)
        super().handle()

    def send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, code, obj):
        self.send(code, json.dumps(obj, indent=2, ensure_ascii=False) + "\n", "application/json; charset=utf-8")

    def do_HEAD(self):
        self.do_GET()


class PublishHandler(Base):
    def do_GET(self):
        url = urlparse(self.path)
        REQ_COUNTER[0] += 1
        rid = REQ_COUNTER[0]
        start = time.time()
        write("request", "%s [%d] -> %s %s HTTP/1.1" % (ts_http(), rid, self.command, self.path))
        code, ctype, extra = 200, "text/html", {}
        try:
            if url.path == "/system/health":
                code, body = 200, "OK publish\n"
            else:
                path, ext = split_path(url.path)
                page = STATE["publish"].get(path)
                if page is None:
                    code, body = 404, "Not found\n"
                elif ext == "model.json":
                    ctype = "application/json"
                    body = json.dumps(page, ensure_ascii=False)
                elif ext == "html":
                    if page["template"] == "about":
                        extra["Dispatcher"] = "no-cache"
                        if "teamMemberIndex" not in STATE["deployed"]["oak_indexes"]:
                            log("error", "WARN", "o.a.j.o.p.i.Cursors$TraversingCursor",
                                "Traversed 10000 nodes with filter Filter(query=SELECT * FROM [nt:unstructured] "
                                "WHERE [sling:resourceType] = 'demo-site/components/teammember'); "
                                "consider creating an index or changing the query")
                            time.sleep(4)
                    body = render_html(path, page)
                else:
                    code, body = 404, "Not found\n"
        except NullPointer as e:
            log("error", "ERROR", "o.a.s.e.i.SlingRequestProcessorImpl", "service: Uncaught Throwable\n" + java_stack(str(e)))
            code, body = 500, "Internal Server Error\n"
        ms = int((time.time() - start) * 1000)
        write("request", "%s [%d] <- %d %s %dms" % (ts_http(), rid, code, ctype, ms))
        self.send(code, body, ctype + "; charset=utf-8", extra)


class DispatcherHandler(Base):
    def flog(self, code, ms, action):
        write("dispatcher", '[%s] [I] [pid 4242] "%s %s" %d [publishfarm/0] %dms "localhost:%d" %s'
              % (ts_http(), self.command, self.path, code, ms, DISPATCHER_PORT, action))

    def do_POST(self):
        if urlparse(self.path).path == "/dispatcher/invalidate.cache":
            handle = self.headers.get("CQ-Handle", "")
            if not handle:
                return self.send(400, "Missing CQ-Handle header\n")
            with LOCK:
                keys = [k for k in STATE["cache"] if k.startswith(handle)]
                for k in keys:
                    del STATE["cache"][k]
            write("dispatcher", "[%s] [I] [pid 4242] Activation detected: action=%s [%s], %d files invalidated"
                  % (ts_http(), self.headers.get("CQ-Action", "Activate"), handle, len(keys)))
            return self.send(200, "OK invalidated %d\n" % len(keys))
        self.send(405, "Method not allowed\n")

    def do_GET(self):
        start = time.time()
        url = urlparse(self.path)
        if url.path == "/system/health":
            return self.send(200, "OK dispatcher\n")
        allowed = False
        for rule in STATE["deployed"]["dispatcher_filters"]:
            if fnmatch.fnmatch(url.path, rule["glob"]):
                allowed = rule["type"] == "allow"
        if not allowed:
            write("dispatcher", "[%s] [D] [pid 4242] Filter rejects: %s %s HTTP/1.1" % (ts_http(), self.command, self.path))
            self.flog(404, 0, "blocked")
            return self.send(404, "Not found\n")
        key = url.path
        cacheable = not url.query
        with LOCK:
            hit = STATE["cache"].get(key) if cacheable else None
        if hit:
            body, when = hit
            self.flog(200, int((time.time() - start) * 1000), "cache-hit")
            return self.send(200, body, "text/html; charset=utf-8" if key.endswith(".html") else "application/json",
                             {"X-Cache": "HIT", "Age": str(int(time.time() - when)),
                              "Last-Modified": datetime.fromtimestamp(when).strftime("%a, %d %b %Y %H:%M:%S"),
                              "Cache-Control": "max-age=300"})
        try:
            resp = urlopen(Request("http://localhost:%d%s" % (PUBLISH_PORT, self.path), method=self.command), timeout=30)
            code, body, hdrs = resp.status, resp.read(), resp.headers
        except HTTPError as e:
            code, body, hdrs = e.code, e.read(), e.headers
        except URLError:
            self.flog(502, int((time.time() - start) * 1000), "backend-unavailable")
            return self.send(502, "Bad Gateway\n")
        reason = "cache-miss"
        if code == 200 and cacheable and self.command == "GET" and hdrs.get("Dispatcher") != "no-cache":
            with LOCK:
                STATE["cache"][key] = (body, time.time())
        elif code == 200:
            reason = "not-cacheable (" + ("query string" if not cacheable else "Dispatcher: no-cache") + ")"
        self.flog(code, int((time.time() - start) * 1000), reason)
        self.send(code, body, hdrs.get("Content-Type", "text/html"),
                  {"X-Cache": "MISS", "Last-Modified": datetime.now().strftime("%a, %d %b %Y %H:%M:%S")})


class AuthorHandler(Base):
    def authorized(self):
        expected = "Basic " + base64.b64encode(b"admin:admin").decode()
        if self.headers.get("Authorization") == expected:
            return True
        self.send(401, "Unauthorized: use -u admin:admin\n", headers={"WWW-Authenticate": 'Basic realm="CMS Lab"'})
        return False

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/system/health":
            return self.send(200, "OK author\n")
        if not self.authorized():
            return
        if url.path == "/bin/queue":
            with LOCK:
                q = copy.deepcopy(STATE["queue"])
            status = "blocked" if q and q[0].get("blocking") else ("idle" if not q else "running")
            return self.send_json(200, {"agent": "publish", "status": status, "items": q})
        if url.path == "/bin/flushagent":
            return self.send_json(200, {"agent": "dispatcher-flush",
                                        "transportUri": "http://localhost:%d/dispatcher/invalidate.cache" % STATE["flush_port"]})
        path, ext = split_path(url.path)
        page = STATE["author"].get(path)
        if page is None:
            return self.send(404, "Not found\n")
        if ext == "json":
            return self.send_json(200, dict(page, lastPublished=STATE["published_at"].get(path)))
        return self.send(200, "<h1>[AUTHOR] %s</h1><p>%s</p><pre>%s</pre>"
                         % (page["title"], page["body"], json.dumps(page, indent=2, ensure_ascii=False)))

    def do_POST(self):
        if not self.authorized():
            return
        url = urlparse(self.path)
        qs = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/edit":
            path = qs.pop("path", None)
            if path not in STATE["author"]:
                return self.send(404, "Page does not exist on author\n")
            with LOCK:
                STATE["author"][path].update(qs)
            log("error", "INFO", "c.d.wcm.core.impl.PageManagerImpl", "Page modified %s by user admin: %s" % (path, qs))
            return self.send(200, "OK edited on author (not published yet)\n")
        if url.path == "/bin/replicate":
            path = qs.get("path")
            if path not in STATE["author"]:
                return self.send(404, "Page does not exist on author\n")
            with LOCK:
                item = {"id": STATE["next_id"], "path": path, "action": "ACTIVATE", "attempts": 0}
                STATE["next_id"] += 1
                STATE["queue"].append(item)
            log("replication", "INFO", "c.d.r.agent.publish", "Queue item %d added: ACTIVATE %s" % (item["id"], path))
            return self.send(200, "OK queued (id %d)\n" % item["id"])
        if url.path == "/bin/queue/remove":
            with LOCK:
                before = len(STATE["queue"])
                STATE["queue"] = [i for i in STATE["queue"] if str(i["id"]) != qs.get("id")]
                removed = before - len(STATE["queue"])
            log("replication", "INFO", "c.d.r.agent.publish", "Queue item %s removed by admin" % qs.get("id"))
            return self.send(200 if removed else 404, "OK removed\n" if removed else "That id does not exist\n")
        if url.path == "/bin/flushagent":
            try:
                STATE["flush_port"] = int(qs.get("port", ""))
            except ValueError:
                return self.send(400, "Use ?port=NUMBER\n")
            log("replication", "INFO", "c.d.r.agent.flush", "Flush agent transportUri changed to port %d" % STATE["flush_port"])
            return self.send(200, "OK flush agent -> port %d\n" % STATE["flush_port"])
        if url.path == "/bin/cloudmanager/pipeline/start":
            threading.Thread(target=run_pipeline, name="pipeline", daemon=True).start()
            return self.send(200, "Pipeline started. Follow logs/pipeline.log\n")
        self.send(404, "Not found\n")


# --------------------------------------------------------------------------
# Background workers
# --------------------------------------------------------------------------

def flush(path):
    try:
        req = Request("http://localhost:%d/dispatcher/invalidate.cache" % STATE["flush_port"], method="POST",
                      headers={"CQ-Action": "Activate", "CQ-Handle": path})
        urlopen(req, timeout=5).read()
        log("replication", "INFO", "c.d.r.agent.flush", "Flush agent 'dispatcher-flush': invalidated %s" % path)
    except (URLError, OSError) as e:
        log("replication", "WARN", "c.d.r.agent.flush",
            "Flush agent 'dispatcher-flush': java.net.ConnectException: Connection refused (localhost:%d). "
            "Invalidation skipped for %s (%s)" % (STATE["flush_port"], path, e.__class__.__name__))


def queue_worker():
    threading.current_thread().name = "replication-queue"
    while True:
        time.sleep(2)
        with LOCK:
            item = STATE["queue"][0] if STATE["queue"] else None
            waiting = len(STATE["queue"])
        if not item:
            continue
        if item.get("blocking"):
            item["attempts"] += 1
            log("replication", "ERROR", "c.d.r.agent.publish",
                "Replication (ACTIVATE) of %s failed: java.io.IOException: Payload size 2.1 GB exceeds the configured "
                "limit of 1 GB; item will be retried (attempt %d)" % (item["path"], item["attempts"]))
            log("replication", "INFO", "c.d.r.agent.publish", "Queue 'publish' is blocked: %d items waiting" % waiting)
            continue
        with LOCK:
            STATE["publish"][item["path"]] = copy.deepcopy(STATE["author"][item["path"]])
            STATE["published_at"][item["path"]] = ts_aem()
            STATE["queue"].pop(0)
        log("replication", "INFO", "c.d.r.agent.publish", "Replication (ACTIVATE) of %s successful" % item["path"])
        flush(item["path"])


def run_pipeline():
    steps = ["Build & Unit Testing", "Code Scanning", "Build Images", "Deploy to Stage",
             "Stage Testing", "Approval (auto)", "Deploy to Production"]
    write("pipeline", "%s Pipeline 'prod-fullstack' started (execution %d)" % (ts_aem(), random.randint(1000, 9999)))
    try:
        new = json.loads(CONFIG.read_text(encoding="utf-8"))
        assert isinstance(new.get("dispatcher_filters"), list) and isinstance(new.get("oak_indexes"), list)
    except Exception as e:
        write("pipeline", "%s Step 'Build & Unit Testing' FAILED: invalid config_repo.json (%s)" % (ts_aem(), e))
        write("pipeline", "%s Pipeline FAILED. Nothing was deployed to production." % ts_aem())
        return
    for s in steps:
        time.sleep(1)
        write("pipeline", "%s Step '%s' OK" % (ts_aem(), s))
    with LOCK:
        STATE["deployed"] = new
        STATE["cache"].clear()
    write("pipeline", "%s Pipeline FINISHED. Configuration deployed; dispatcher cache fully cleared." % ts_aem())


# --------------------------------------------------------------------------
# Startup
# --------------------------------------------------------------------------

def serve(port, handler, name):
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        print("ERROR: port %d is in use. Close the other lab instance." % port)
        sys.exit(1)
    srv.tname = name
    t = threading.Thread(target=srv.serve_forever, name=name, daemon=True)
    t.start()


def main():
    ap = argparse.ArgumentParser(description="Simulated CMS lab")
    ap.add_argument("--scenario", type=int, default=0, choices=range(0, 7))
    args = ap.parse_args()
    sc = args.scenario
    shown = sc
    if sc == 6:
        sc = random.randint(1, 5)
        (BASE / ".surprise").write_text(str(sc), encoding="utf-8")
    LOGS.mkdir(exist_ok=True)
    for f in LOGS.glob("*.log"):
        f.unlink()
    STATE.update(build_state(sc))
    threading.current_thread().name = "startup"
    prepare_scenario()
    serve(PUBLISH_PORT, PublishHandler, "qtp-publish")
    serve(DISPATCHER_PORT, DispatcherHandler, "dispatcher")
    serve(AUTHOR_PORT, AuthorHandler, "qtp-author")
    threading.Thread(target=queue_worker, daemon=True).start()
    title, desc = TICKETS[sc]
    print("=" * 72)
    print(" CMS lab - scenario %d%s" % (shown, " (surprise)" if shown == 6 else ""))
    print("=" * 72)
    print(" Author:     http://localhost:%d  (admin/admin)" % AUTHOR_PORT)
    print(" Publish:    http://localhost:%d" % PUBLISH_PORT)
    print(" Dispatcher: http://localhost:%d  <- the 'live site'" % DISPATCHER_PORT)
    print(" Logs:       %s" % LOGS)
    print("-" * 72)
    print(" TICKET: %s" % title)
    print(" %s" % desc)
    print("-" * 72)
    print(" Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nLab stopped.")


if __name__ == "__main__":
    main()
