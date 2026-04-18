#!/usr/bin/env python3
"""
server.py — Invite-Only Phone Review Site
Run with: python3 server.py
"""

import json
import os
import re
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import db

PORT = int(os.environ.get('PORT', 3000))
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'public')

MIME_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.css':  'text/css; charset=utf-8',
    '.js':   'application/javascript; charset=utf-8',
    '.json': 'application/json',
    '.png':  'image/png',
    '.jpg':  'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif':  'image/gif',
    '.svg':  'image/svg+xml',
    '.ico':  'image/x-icon',
}


def normalize_phone(number: str) -> str:
    return re.sub(r'\D', '', number)


# ─────────────────────────────────────────────────────────────────────────────
# Request Handler
# ─────────────────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        # Simple one-line access log
        print(f"  {self.address_string()} {fmt % args}")

    # ── Low-level helpers ────────────────────────────────────────────────────

    def get_cookies(self) -> dict:
        cookies = {}
        for part in self.headers.get('Cookie', '').split(';'):
            part = part.strip()
            if '=' in part:
                k, v = part.split('=', 1)
                cookies[k.strip()] = v.strip()
        return cookies

    def get_session_user(self):
        token = self.get_cookies().get('session')
        if not token:
            return None
        conn = db.get_db()
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON s.user_id = u.id WHERE s.token = ?",
            (token,)
        ).fetchone()
        conn.close()
        return dict(row) if row else None

    def require_auth(self):
        user = self.get_session_user()
        if not user:
            self.send_json({'error': 'Unauthorized'}, 401)
        return user

    def get_body(self) -> dict:
        length = int(self.headers.get('Content-Length', 0))
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except Exception:
            return {}

    def send_json(self, data, status: int = 200):
        body = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message: str, status: int = 400):
        self.send_json({'error': message}, status)

    def send_json_with_cookie(self, data, cookie: str, status: int = 200):
        body = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(body)

    # ── Static file serving ──────────────────────────────────────────────────

    def serve_static(self, path: str):
        if path == '/':
            path = '/index.html'
        # Strip query string just in case it leaked in
        path = path.split('?')[0]
        safe = os.path.normpath(path.lstrip('/'))
        file_path = os.path.join(STATIC_DIR, safe)

        # Security: must stay inside STATIC_DIR
        if not file_path.startswith(STATIC_DIR + os.sep) and file_path != STATIC_DIR:
            self.send_response(403)
            self.end_headers()
            return

        # If no extension given, try appending .html (handles /register, /login, etc.)
        if not os.path.isfile(file_path) and '.' not in os.path.basename(file_path):
            file_path += '.html'

        if not os.path.isfile(file_path):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'404 Not Found')
            return

        _, ext = os.path.splitext(file_path)
        mime = MIME_TYPES.get(ext.lower(), 'application/octet-stream')
        with open(file_path, 'rb') as f:
            content = f.read()

        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    # ── Auth routes ──────────────────────────────────────────────────────────

    def handle_auth_register(self):
        body      = self.get_body()
        username  = (body.get('username') or '').strip()
        password  = body.get('password') or ''
        code      = (body.get('code') or '').strip()

        if not username or not password or not code:
            return self.send_error_json('username, password, and invite code are required')
        if len(username) < 3 or len(username) > 30:
            return self.send_error_json('Username must be 3–30 characters')
        if not re.match(r'^[a-zA-Z0-9_]+$', username):
            return self.send_error_json('Username may only contain letters, numbers, and underscores')
        if len(password) < 6:
            return self.send_error_json('Password must be at least 6 characters')

        conn   = db.get_db()
        invite = conn.execute(
            "SELECT * FROM invites WHERE code = ? AND used_by IS NULL", (code,)
        ).fetchone()
        if not invite:
            conn.close()
            return self.send_error_json('Invalid or already-used invite code', 400)

        if conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
            conn.close()
            return self.send_error_json('Username already taken', 409)

        hashed     = db.hash_password(password)
        invited_by = invite['created_by']

        conn.execute(
            "INSERT INTO users (username, password_hash, invited_by) VALUES (?, ?, ?)",
            (username, hashed, invited_by)
        )
        user_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "UPDATE invites SET used_by = ?, used_at = datetime('now') WHERE code = ?",
            (user_id, code)
        )
        token = secrets.token_hex(32)
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))
        conn.commit()
        conn.close()

        self.send_json_with_cookie(
            {'id': user_id, 'username': username},
            f'session={token}; HttpOnly; Path=/; SameSite=Lax'
        )

    def handle_auth_login(self):
        body     = self.get_body()
        username = (body.get('username') or '').strip()
        password = body.get('password') or ''

        if not username or not password:
            return self.send_error_json('username and password are required')

        conn = db.get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if not user or not db.verify_password(password, user['password_hash']):
            conn.close()
            return self.send_error_json('Invalid username or password', 401)

        token = secrets.token_hex(32)
        conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user['id']))
        conn.commit()
        conn.close()

        self.send_json_with_cookie(
            {'id': user['id'], 'username': user['username']},
            f'session={token}; HttpOnly; Path=/; SameSite=Lax'
        )

    def handle_auth_logout(self):
        token = self.get_cookies().get('session')
        if token:
            conn = db.get_db()
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            conn.close()
        self.send_json_with_cookie(
            {'ok': True},
            'session=; HttpOnly; Path=/; Max-Age=0'
        )

    def handle_auth_me(self):
        user = self.require_auth()
        if not user:
            return
        self.send_json({'id': user['id'], 'username': user['username']})

    # ── Invite routes ────────────────────────────────────────────────────────

    def handle_create_invite(self):
        user = self.require_auth()
        if not user:
            return
        code = secrets.token_urlsafe(12)
        conn = db.get_db()
        conn.execute("INSERT INTO invites (code, created_by) VALUES (?, ?)", (code, user['id']))
        conn.commit()
        invite_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        self.send_json({'id': invite_id, 'code': code, 'link': f'/register?code={code}'}, 201)

    def handle_get_invites(self):
        user = self.require_auth()
        if not user:
            return
        conn = db.get_db()
        rows = conn.execute('''
            SELECT i.id, i.code, i.created_at, i.used_at,
                   u.username AS used_by_username
            FROM invites i
            LEFT JOIN users u ON i.used_by = u.id
            WHERE i.created_by = ?
            ORDER BY i.created_at DESC
        ''', (user['id'],)).fetchall()
        conn.close()
        result = [{
            'id':         r['id'],
            'code':       r['code'],
            'created_at': r['created_at'],
            'used':       r['used_at'] is not None,
            'used_at':    r['used_at'],
            'used_by':    r['used_by_username'],
        } for r in rows]
        self.send_json(result)

    # ── Phone routes ─────────────────────────────────────────────────────────

    def handle_phones_recent(self):
        user = self.require_auth()
        if not user:
            return
        conn = db.get_db()
        rows = conn.execute('''
            SELECT p.id, p.number, p.name, p.created_at,
                   u.username AS added_by,
                   COUNT(r.id) AS review_count,
                   ROUND(AVG(CAST(r.rating AS REAL)), 1) AS avg_rating
            FROM phone_numbers p
            LEFT JOIN users u ON p.added_by = u.id
            LEFT JOIN reviews r ON p.id = r.phone_id
            GROUP BY p.id
            ORDER BY p.created_at DESC
            LIMIT 20
        ''').fetchall()
        conn.close()
        self.send_json([{
            'id': r['id'], 'number': r['number'], 'name': r['name'],
            'added_by': r['added_by'], 'created_at': r['created_at'],
            'review_count': r['review_count'], 'avg_rating': r['avg_rating'],
        } for r in rows])

    def handle_phone_search(self):
        user = self.require_auth()
        if not user:
            return
        q    = self.query_params.get('q', [''])[0].strip()
        norm = normalize_phone(q)

        if not q:
            return self.send_json([])

        conn = db.get_db()
        if norm:
            rows = conn.execute('''
                SELECT p.id, p.number, p.name, p.created_at,
                       u.username AS added_by,
                       COUNT(r.id) AS review_count,
                       ROUND(AVG(CAST(r.rating AS REAL)), 1) AS avg_rating
                FROM phone_numbers p
                LEFT JOIN users u ON p.added_by = u.id
                LEFT JOIN reviews r ON p.id = r.phone_id
                WHERE p.number LIKE ?
                GROUP BY p.id
                ORDER BY p.created_at DESC
                LIMIT 20
            ''', (f'%{norm}%',)).fetchall()
        else:
            rows = conn.execute('''
                SELECT p.id, p.number, p.name, p.created_at,
                       u.username AS added_by,
                       COUNT(r.id) AS review_count,
                       ROUND(AVG(CAST(r.rating AS REAL)), 1) AS avg_rating
                FROM phone_numbers p
                LEFT JOIN users u ON p.added_by = u.id
                LEFT JOIN reviews r ON p.id = r.phone_id
                WHERE p.name LIKE ?
                GROUP BY p.id
                ORDER BY p.created_at DESC
                LIMIT 20
            ''', (f'%{q}%',)).fetchall()
        conn.close()

        self.send_json([{
            'id':           r['id'],
            'number':       r['number'],
            'name':         r['name'],
            'added_by':     r['added_by'],
            'created_at':   r['created_at'],
            'review_count': r['review_count'],
            'avg_rating':   r['avg_rating'],
        } for r in rows])

    def handle_get_phone(self, phone_id: str):
        user = self.require_auth()
        if not user:
            return
        conn = db.get_db()
        row = conn.execute('''
            SELECT p.id, p.number, p.name, p.created_at,
                   u.username AS added_by,
                   COUNT(r.id) AS review_count,
                   ROUND(AVG(CAST(r.rating AS REAL)), 1) AS avg_rating
            FROM phone_numbers p
            LEFT JOIN users u ON p.added_by = u.id
            LEFT JOIN reviews r ON p.id = r.phone_id
            WHERE p.id = ?
            GROUP BY p.id
        ''', (int(phone_id),)).fetchone()
        conn.close()

        if not row:
            return self.send_error_json('Phone number not found', 404)
        self.send_json({
            'id':           row['id'],
            'number':       row['number'],
            'name':         row['name'],
            'added_by':     row['added_by'],
            'created_at':   row['created_at'],
            'review_count': row['review_count'],
            'avg_rating':   row['avg_rating'],
        })

    def handle_create_phone(self):
        user = self.require_auth()
        if not user:
            return
        body   = self.get_body()
        number = (body.get('number') or '').strip()
        name   = (body.get('name') or '').strip() or None

        if not number:
            return self.send_error_json('number is required')

        norm = normalize_phone(number)
        if len(norm) < 7:
            return self.send_error_json('Please enter a valid phone number (at least 7 digits)')

        conn = db.get_db()
        if conn.execute("SELECT id FROM phone_numbers WHERE number = ?", (norm,)).fetchone():
            conn.close()
            return self.send_error_json('This phone number already exists', 409)

        conn.execute(
            "INSERT INTO phone_numbers (number, name, added_by) VALUES (?, ?, ?)",
            (norm, name, user['id'])
        )
        conn.commit()
        phone_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        self.send_json({'id': phone_id, 'number': norm, 'name': name}, 201)

    def handle_update_phone(self, phone_id: str):
        user = self.require_auth()
        if not user:
            return
        body = self.get_body()
        name = (body.get('name') or '').strip() or None

        conn = db.get_db()
        if not conn.execute("SELECT id FROM phone_numbers WHERE id = ?", (int(phone_id),)).fetchone():
            conn.close()
            return self.send_error_json('Phone number not found', 404)

        conn.execute("UPDATE phone_numbers SET name = ? WHERE id = ?", (name, int(phone_id)))
        conn.commit()
        conn.close()
        self.send_json({'ok': True, 'name': name})

    # ── Review routes ────────────────────────────────────────────────────────

    def handle_get_reviews(self):
        user = self.require_auth()
        if not user:
            return
        phone_id = self.query_params.get('phone_id', [''])[0]
        if not phone_id:
            return self.send_error_json('phone_id is required')

        conn = db.get_db()
        rows = conn.execute('''
            SELECT r.id, r.rating, r.text, r.created_at,
                   u.username AS reviewer
            FROM reviews r
            JOIN users u ON r.user_id = u.id
            WHERE r.phone_id = ?
            ORDER BY r.created_at DESC
        ''', (int(phone_id),)).fetchall()
        conn.close()
        self.send_json([dict(r) for r in rows])

    def handle_create_review(self):
        user = self.require_auth()
        if not user:
            return
        body     = self.get_body()
        phone_id = body.get('phone_id')
        rating   = body.get('rating')
        text     = (body.get('text') or '').strip() or None

        if not phone_id or rating is None:
            return self.send_error_json('phone_id and rating are required')
        try:
            rating = int(rating)
            if not 1 <= rating <= 5:
                raise ValueError()
        except (ValueError, TypeError):
            return self.send_error_json('rating must be an integer 1–5')

        conn = db.get_db()
        if not conn.execute("SELECT id FROM phone_numbers WHERE id = ?", (int(phone_id),)).fetchone():
            conn.close()
            return self.send_error_json('Phone number not found', 404)

        conn.execute(
            "INSERT INTO reviews (phone_id, user_id, rating, text) VALUES (?, ?, ?, ?)",
            (int(phone_id), user['id'], rating, text)
        )
        conn.commit()
        review_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.close()
        self.send_json({'id': review_id, 'ok': True}, 201)

    # ── Routing ──────────────────────────────────────────────────────────────

    ROUTES = {
        'GET': [
            (r'^/api/auth/me$',          'handle_auth_me',       False),
            (r'^/api/invites$',          'handle_get_invites',   False),
            (r'^/api/phones/recent$',    'handle_phones_recent', False),
            (r'^/api/phones/search$',    'handle_phone_search',  False),
            (r'^/api/phones/(\d+)$',     'handle_get_phone',     True),
            (r'^/api/reviews$',          'handle_get_reviews',   False),
        ],
        'POST': [
            (r'^/api/auth/register$',    'handle_auth_register', False),
            (r'^/api/auth/login$',       'handle_auth_login',    False),
            (r'^/api/auth/logout$',      'handle_auth_logout',   False),
            (r'^/api/invites$',          'handle_create_invite', False),
            (r'^/api/phones$',           'handle_create_phone',  False),
            (r'^/api/reviews$',          'handle_create_review', False),
        ],
        'PUT': [
            (r'^/api/phones/(\d+)$',     'handle_update_phone',  True),
        ],
    }

    def _dispatch(self, method: str):
        parsed            = urlparse(self.path)
        path              = parsed.path
        self.query_params = parse_qs(parsed.query)

        if method == 'GET' and not path.startswith('/api/'):
            return self.serve_static(path)

        for pattern, handler_name, has_param in self.ROUTES.get(method, []):
            m = re.match(pattern, path)
            if m:
                handler = getattr(self, handler_name)
                if has_param:
                    handler(*m.groups())
                else:
                    handler()
                return

        self.send_error_json('Not found', 404)

    def do_GET(self):  self._dispatch('GET')
    def do_POST(self): self._dispatch('POST')
    def do_PUT(self):  self._dispatch('PUT')


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    bootstrap_code = db.init_db()

    print(f"\n  Phone Review Site")
    print(f"  Running at: http://localhost:{PORT}\n")

    if bootstrap_code:
        sep = '─' * 52
        print(f"  {sep}")
        print(f"  First run detected — use this link to register")
        print(f"  the first account:")
        print()
        print(f"  http://localhost:{PORT}/register?code={bootstrap_code}")
        print(f"  {sep}\n")

    server = HTTPServer(('0.0.0.0', PORT), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Server stopped.")
        sys.exit(0)
