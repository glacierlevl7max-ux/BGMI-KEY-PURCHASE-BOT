import os, json, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, File, UploadFile, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'data'
UPLOAD_DIR = BASE_DIR / 'uploads'
DB_PATH = DATA_DIR / 'store.db'
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
BOT_TOKEN = os.getenv('BOT_TOKEN', '').strip()
OWNER_PANEL_PIN = os.getenv('OWNER_PANEL_PIN', '1234').strip()
PUBLIC_BASE_URL = os.getenv('PUBLIC_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')

app = FastAPI(title='Purchase Store Backend')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
app.mount('/files', StaticFiles(directory=str(UPLOAD_DIR)), name='files')

DEFAULT_PRODUCTS = [
    {'slug':'infinite-loader','name':'Infinite Loader','headline':'Purchase Keys Available','description':'Premium plans for Infinite Loader.','plans':[{'label':'5hr','price':20},{'label':'1 Day','price':50},{'label':'1 Week','price':250},{'label':'1 Month','price':500},{'label':'60 Days','price':700}]},
    {'slug':'draco','name':'DRACO','headline':'Purchase Keys Available','description':'Premium plans for DRACO.','plans':[{'label':'1 Day','price':50},{'label':'1 Week','price':200},{'label':'1 Month','price':400}]},
    {'slug':'aruix-key','name':'ARUIX KEY','headline':'Purchase Keys Available','description':'Premium plans for ARUIX KEY.','plans':[{'label':'6hr','price':25},{'label':'1 Day','price':80},{'label':'3 Days','price':240},{'label':'1 Week','price':450},{'label':'1 Month','price':1300}]},
    {'slug':'win-ios','name':'WIN IOS','headline':'Purchase Keys Available','description':'Premium plans for WIN IOS.','plans':[{'label':'1 Day','price':120},{'label':'1 Week','price':450},{'label':'1 Month','price':700}]},
    {'slug':'bgmi-gold-id','name':'BGMI Gold ID','headline':'Purchase Keys Available','description':'BGMI Gold ID product listing.','plans':[{'label':'1 ID','price':70}]},
    {'slug':'bgmi-premium-id','name':'BGMI Premium ID','headline':'Purchase Keys Available','description':'BGMI Premium ID with images and description.','plans':[{'label':'Buy ID','price':0}]},
]

def now(): return datetime.now(timezone.utc).isoformat()
def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init():
    with db() as x:
        x.execute("CREATE TABLE IF NOT EXISTS products(slug TEXT PRIMARY KEY,name TEXT,headline TEXT,description TEXT,plans_json TEXT,template_text TEXT DEFAULT '',active INTEGER DEFAULT 1)")
        x.execute("CREATE TABLE IF NOT EXISTS product_assets(id INTEGER PRIMARY KEY AUTOINCREMENT,slug TEXT,asset_type TEXT,file_path TEXT)")
        x.execute("CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY AUTOINCREMENT,slug TEXT,item_text TEXT,claim_limit INTEGER DEFAULT 1,claim_count INTEGER DEFAULT 0,active INTEGER DEFAULT 1,added_at TEXT)")
        x.execute("CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY AUTOINCREMENT,customer_name TEXT,customer_username TEXT DEFAULT '',telegram_id TEXT DEFAULT '',slug TEXT,product_name TEXT,plan_label TEXT,price INTEGER,proof_file TEXT DEFAULT '',note TEXT DEFAULT '',status TEXT DEFAULT 'pending',assigned_item TEXT DEFAULT '',created_at TEXT,updated_at TEXT)")
        x.execute("CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT)")
        x.execute("INSERT OR IGNORE INTO settings(k,v) VALUES('support_text',?)", ('OWNER @mr_shoaib_gamer',))
        for p in DEFAULT_PRODUCTS:
            x.execute("INSERT OR IGNORE INTO products(slug,name,headline,description,plans_json,active) VALUES(?,?,?,?,?,1)", (p['slug'],p['name'],p['headline'],p['description'],json.dumps(p['plans'])))
        x.commit()
init()

def rows(q,a=()):
    with db() as x:
        return [dict(r) for r in x.execute(q,a).fetchall()]

def one(q,a=()):
    with db() as x:
        r = x.execute(q,a).fetchone()
        return dict(r) if r else None

def put_order(*a):
    with db() as x:
        cur = x.execute("INSERT INTO orders(customer_name,customer_username,telegram_id,slug,product_name,plan_label,price,proof_file,note,status,assigned_item,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'pending','',?,?)", a)
        x.commit()
        return cur.lastrowid

def assign_item(slug):
    with db() as x:
        r = x.execute("SELECT id,item_text,claim_limit,claim_count FROM inventory WHERE slug=? AND active=1 AND claim_count<claim_limit ORDER BY id ASC LIMIT 1", (slug,)).fetchone()
        if not r:
            return ''
        newc = r['claim_count'] + 1
        x.execute("UPDATE inventory SET claim_count=?,active=? WHERE id=?", (newc, 1 if newc < r['claim_limit'] else 0, r['id']))
        x.commit()
        return r['item_text']

async def tg_send(tid, text):
    if not BOT_TOKEN or not tid:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.post(f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage', json={'chat_id':tid,'text':text,'parse_mode':'HTML'})
    except Exception:
        pass

@app.get('/')
def home(): return {'ok': True}

@app.get('/api/products')
def api_products():
    out = []
    for p in rows("SELECT * FROM products WHERE active=1 ORDER BY rowid ASC"):
        out.append({**p, 'plans': json.loads(p['plans_json']), 'assets': rows("SELECT asset_type,file_path FROM product_assets WHERE slug=? ORDER BY id ASC", (p['slug'],)), 'available': one("SELECT COUNT(*) c FROM inventory WHERE slug=? AND active=1 AND claim_count<claim_limit", (p['slug'],))['c']})
    return {'products': out}

@app.get('/api/product/{slug}')
def api_product(slug: str):
    p = one('SELECT * FROM products WHERE slug=?', (slug,))
    if not p:
        raise HTTPException(404)
    p['plans'] = json.loads(p['plans_json'])
    p['assets'] = rows('SELECT id,asset_type,file_path FROM product_assets WHERE slug=? ORDER BY id ASC', (slug,))
    return p

@app.get('/api/history/{telegram_id}')
def api_history(telegram_id: str):
    return {'orders': rows('SELECT * FROM orders WHERE telegram_id=? ORDER BY id DESC', (telegram_id,))}

@app.get('/api/orders/pending')
def api_pending(x_owner_pin: str = Header(default='')):
    if x_owner_pin != OWNER_PANEL_PIN:
        raise HTTPException(401)
    return {'orders': rows("SELECT * FROM orders WHERE status='pending' ORDER BY id DESC")}

@app.get('/api/stats')
def api_stats(x_owner_pin: str = Header(default='')):
    if x_owner_pin != OWNER_PANEL_PIN:
        raise HTTPException(401)
    with db() as x:
        users = x.execute("SELECT COUNT(DISTINCT telegram_id) c FROM orders WHERE telegram_id<>''").fetchone()['c']
        orders = x.execute("SELECT COUNT(*) c FROM orders").fetchone()['c']
        pending = x.execute("SELECT COUNT(*) c FROM orders WHERE status='pending'").fetchone()['c']
        approved = x.execute("SELECT COUNT(*) c FROM orders WHERE status='approved'").fetchone()['c']
    return {'users': users, 'orders': orders, 'pending': pending, 'approved': approved}

@app.post('/api/customer/order')
async def customer_order(customer_name: str = Form(...), customer_username: str = Form(''), telegram_id: str = Form(''), slug: str = Form(...), plan_label: str = Form(...), price: int = Form(...), note: str = Form(''), proof: UploadFile = File(...)):
    p = one('SELECT * FROM products WHERE slug=?', (slug,))
    if not p:
        raise HTTPException(404)
    ext = Path(proof.filename or 'proof.png').suffix or '.png'
    fp = UPLOAD_DIR / f'{uuid.uuid4().hex}{ext}'
    fp.write_bytes(await proof.read())
    oid = put_order(customer_name, customer_username, telegram_id, slug, p['name'], plan_label, int(price), str(fp), note, now(), now())
    return {'ok': True, 'order_id': oid, 'message': 'Please wait for payment verification. Any issues please contact OWNER @mr_shoaib_gamer'}

@app.post('/api/orders/{order_id}/approve')
async def approve(order_id: int, x_owner_pin: str = Header(default='')):
    if x_owner_pin != OWNER_PANEL_PIN:
        raise HTTPException(401)
    with db() as x:
        o = x.execute('SELECT * FROM orders WHERE id=?', (order_id,)).fetchone()
        if not o:
            raise HTTPException(404)
        item = assign_item(o['slug'])
        x.execute('UPDATE orders SET status=\'approved\',assigned_item=?,updated_at=? WHERE id=?', (item, now(), order_id))
        x.commit()
    await tg_send(o['telegram_id'], f"✅ <b>Order Approved</b>\n\nProduct: <b>{o['product_name']}</b>\nPlan: <b>{o['plan_label']}</b>\nPrice: <b>{o['price']}</b>\nDelivered: <code>{item or 'No inventory item configured'}</code>\n\nPlease wait for payment verification.\nAny issues please contact:\nOWNER @mr_shoaib_gamer")
    return {'ok': True, 'assigned_item': item}

@app.post('/api/orders/{order_id}/reject')
async def reject(order_id: int, reason: str = Form('Rejected'), x_owner_pin: str = Header(default='')):
    if x_owner_pin != OWNER_PANEL_PIN:
        raise HTTPException(401)
    with db() as x:
        o = x.execute('SELECT * FROM orders WHERE id=?', (order_id,)).fetchone()
        if not o:
            raise HTTPException(404)
        x.execute("UPDATE orders SET status='rejected',updated_at=? WHERE id=?", (now(), order_id))
        x.commit()
    await tg_send(o['telegram_id'], f"❌ <b>Order Rejected</b>\n\nProduct: <b>{o['product_name']}</b>\nPlan: <b>{o['plan_label']}</b>\nReason: {reason}")
    return {'ok': True}

@app.post('/api/products/{slug}/set')
def set_product(slug: str, name: str = Form(...), headline: str = Form(...), description: str = Form(...), plans_json: str = Form(...), template_text: str = Form(''), active: int = Form(1), x_owner_pin: str = Header(default='')):
    if x_owner_pin != OWNER_PANEL_PIN:
        raise HTTPException(401)
    with db() as x:
        x.execute('UPDATE products SET name=?,headline=?,description=?,plans_json=?,template_text=?,active=? WHERE slug=?', (name,headline,description,plans_json,template_text,int(active),slug)); x.commit()
    return {'ok': True}

@app.post('/api/products/{slug}/add-inventory')
async def add_inventory(slug: str, items_text: str = Form(...), claim_limit: int = Form(1), x_owner_pin: str = Header(default='')):
    if x_owner_pin != OWNER_PANEL_PIN:
        raise HTTPException(401)
    lines = [s.strip() for s in items_text.splitlines() if s.strip()]
    with db() as x:
        for line in lines:
            x.execute('INSERT INTO inventory(slug,item_text,claim_limit,claim_count,active,added_at) VALUES(?,?,?,?,1,?)', (slug,line,int(claim_limit),0,now()))
        x.commit()
    return {'ok': True, 'added': len(lines)}

@app.get('/customer')
def customer_page(): return FileResponse(BASE_DIR/'customer_app'/'index.html')
@app.get('/owner')
def owner_page(): return FileResponse(BASE_DIR/'owner_app'/'index.html')
