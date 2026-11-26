"""Local research prototype. HTTP binds to loopback; no cloud credentials needed."""
import argparse
import json
import math
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

SOURCES = ['incense', 'frying', 'boiling', 'mosquito_coil', 'cleaning', 'crowded', 'outdoor', 'unknown']


def finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def valid_timestamp(value):
    # Keep integer timestamps within SQLite's supported integer range.
    return finite_number(value) and 0 < value < 2**63


class Store:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS samples (
          home TEXT, node TEXT, room TEXT, boot TEXT, seq INTEGER, ts REAL,
          received REAL, payload TEXT, PRIMARY KEY(home,node,boot,seq));
        CREATE INDEX IF NOT EXISTS sample_time ON samples(home,node,ts);
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY, home TEXT, node TEXT, start REAL, end REAL,
          peak REAL, source TEXT, confidence REAL);
        CREATE TABLE IF NOT EXISTS labels (
          id INTEGER PRIMARY KEY, home TEXT, source TEXT, start REAL, end REAL, details TEXT);
        ''')
        self.state = {}

    def ingest(self, p):
        for k in ('home_id', 'node_id', 'room_id', 'boot_id'):
            if not isinstance(p.get(k), str) or not 1 <= len(p[k]) <= 64:
                raise ValueError('invalid ' + k)
        if type(p.get('seq')) is not int or not 0 <= p['seq'] < 2**63:
            raise ValueError('invalid seq')
        if not valid_timestamp(p.get('ts')):
            raise ValueError('NTP timestamp required; unsynced packets must be quarantined')
        for k in ('pm1', 'pm25', 'pm10', 'co2', 'voc_raw', 'nox_raw', 'humidity', 'temperature'):
            if k in p and not finite_number(p[k]):
                raise ValueError('invalid ' + k)
        with self.lock, self.db:
            cur = self.db.execute('INSERT OR IGNORE INTO samples VALUES(?,?,?,?,?,?,?,?)',
                (p['home_id'], p['node_id'], p['room_id'], p['boot_id'], p['seq'], p['ts'], time.time(), json.dumps(p)))
            if not cur.rowcount:
                return {'duplicate': True}
            self.detect(p)
        return {'duplicate': False}

    def detect(self, p):
        if 'pm25' not in p or p.get('pms_valid') is False:
            return
        key = (p['home_id'], p['node_id'])
        x, ts = p['pm25'], p['ts']
        s = self.state.get(key)
        if s is None or ts - s['ts'] > 30:
            if s and s['event']:
                self.db.execute('UPDATE events SET end=? WHERE id=?', (s['ts'], s['event']))
            self.state[key] = dict(base=x, ts=ts, event=None, high=0, low=0, peak=x)
            return
        if ts <= s['ts']:
            return  # late MQTT delivery is stored but cannot move detector backwards
        s['ts'] = ts
        if s['event'] is None:
            s['high'] = s['high'] + 1 if x > s['base'] + 15 else 0
            if s['high'] >= 3:
                # Similar PM signatures cannot distinguish incense/coil/frying reliably.
                source = 'unknown'
                cur = self.db.execute('INSERT INTO events(home,node,start,peak,source,confidence) VALUES(?,?,?,?,?,?)',
                    (*key, ts, x, source, 0.0))
                s.update(event=cur.lastrowid, peak=x, low=0)
            elif s['high'] == 0:
                s['base'] = 0.98 * s['base'] + 0.02 * x
        else:
            s['peak'] = max(s['peak'], x)
            s['low'] = s['low'] + 1 if x < s['base'] + 5 else 0
            self.db.execute('UPDATE events SET peak=? WHERE id=?', (s['peak'], s['event']))
            if s['low'] >= 10:
                self.db.execute('UPDATE events SET end=? WHERE id=?', (ts, s['event']))
                s.update(event=None, high=0, low=0)

    def query(self, table, home=None, node=None, start=0, end=1e20, room=None):
        if table not in ('samples', 'events', 'labels'):
            raise ValueError('invalid table')
        field = 'ts' if table == 'samples' else 'start'
        sql, args = f'SELECT * FROM {table} WHERE {field} BETWEEN ? AND ?', [start, end]
        for name, value in [('home', home), ('node', node), ('room', room)]:
            if value and (table == 'samples' or name == 'home' or (table == 'events' and name == 'node')):
                sql += f' AND {name}=?'
                args.append(value)
        with self.lock:
            cur = self.db.execute(sql + f' ORDER BY {field} DESC LIMIT 2000', args)
            return [dict(zip([d[0] for d in cur.description], row)) for row in cur.fetchall()]

    def label(self, p):
        if (p.get('source') not in SOURCES or not isinstance(p.get('home_id'), str)
                or not 1 <= len(p['home_id']) <= 64):
            raise ValueError('invalid label')
        start, end = p.get('start'), p.get('end')
        if not valid_timestamp(start) or not valid_timestamp(end) or end <= start:
            raise ValueError('end must follow start')
        details = p.get('details', {})
        if not isinstance(details, dict):
            raise ValueError('details must be an object')
        with self.lock, self.db:
            cur = self.db.execute('INSERT INTO labels(home,source,start,end,details) VALUES(?,?,?,?,?)',
                (p['home_id'], p['source'], start, end, json.dumps(details)))
            return {'id': cur.lastrowid}


def run(store, port):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path == '/health':
                return self.send(200, {'ok': True})
            table = u.path.strip('/')
            if table not in ('samples', 'events', 'labels'):
                return self.send(404, {'error': 'not found'})
            q = parse_qs(u.query)
            try:
                self.send(200, store.query(table, **{k: v[0] for k, v in q.items()}))
            except (ValueError, TypeError) as e:
                self.send(400, {'error': str(e)})

        def do_POST(self):
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 < length <= 16384:
                    raise ValueError('payload must be 1..16384 bytes')
                p = json.loads(self.rfile.read(length))
                if not isinstance(p, dict):
                    raise ValueError('object required')
                if self.path == '/telemetry':
                    result = store.ingest(p)
                elif self.path == '/labels':
                    result = store.label(p)
                else:
                    return self.send(404, {'error': 'not found'})
                self.send(200, result)
            except (ValueError, KeyError, TypeError) as e:
                self.send(400, {'error': str(e)})
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--db', default='indoor.db')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    run(Store(args.db), args.port)
