import os, asyncio
from datetime import datetime, timezone
from pathlib import Path
import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.fsm.storage.memory import MemoryStorage

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / 'data' / 'store.db'
BOT_TOKEN = os.getenv('BOT_TOKEN', '').strip()
PUBLIC_BASE_URL = os.getenv('PUBLIC_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')
OWNER_ID = int(os.getenv('OWNER_ID', '6180067276'))
if not BOT_TOKEN:
    raise RuntimeError('BOT_TOKEN missing')

bot = Bot(BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())

def conn():
    db = aiosqlite.connect(DB_PATH.as_posix())
    db.row_factory = aiosqlite.Row
    return db

async def ensure_db():
    async with conn() as db:
        await db.execute("CREATE TABLE IF NOT EXISTS telegram_users(telegram_id TEXT PRIMARY KEY, username TEXT DEFAULT '', display_name TEXT DEFAULT '', updated_at TEXT DEFAULT '')")
        await db.commit()

async def upsert_user(tid, username, display_name):
    async with conn() as db:
        await db.execute("INSERT INTO telegram_users(telegram_id,username,display_name,updated_at) VALUES(?,?,?,?) ON CONFLICT(telegram_id) DO UPDATE SET username=excluded.username, display_name=excluded.display_name, updated_at=excluded.updated_at", (str(tid), username or '', display_name or '', datetime.now(timezone.utc).isoformat()))
        await db.commit()

def user_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text='🛒 Products'), KeyboardButton(text='📦 History')],[KeyboardButton(text='🆘 Support'), KeyboardButton(text='🌐 Open App')]], resize_keyboard=True, is_persistent=True)

def owner_kb():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text='👑 Owner Panel'), KeyboardButton(text='📊 Stats')],[KeyboardButton(text='🌐 Open Owner App'), KeyboardButton(text='🛒 Products')]], resize_keyboard=True, is_persistent=True)

async def products_text():
    async with aiosqlite.connect(DB_PATH.as_posix()) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute("SELECT slug,name,headline,description,plans_json FROM products WHERE active=1 ORDER BY rowid ASC")).fetchall()
    return '<b>Purchase Keys Available</b>\n\n' + '\n'.join([f"• <b>{r['name']}</b> — {r['headline']}" for r in rows]), [dict(r) for r in rows]

async def history_text(tid):
    async with aiosqlite.connect(DB_PATH.as_posix()) as db:
        db.row_factory = aiosqlite.Row
        rows = await (await db.execute("SELECT * FROM orders WHERE telegram_id=? ORDER BY id DESC LIMIT 10", (str(tid),))).fetchall()
    if not rows:
        return 'No orders found.'
    out = ['<b>Purchase History</b>\n']
    for r in rows:
        buyer = f"@{r['customer_username']}" if r['customer_username'] else r['customer_name']
        out.append(f"• <b>{r['product_name']}</b>\n  Plan: {r['plan_label']} | Price: Rs. {r['price']}\n  Buyer: {buyer}\n  Status: {r['status']}\n  Delivered: {r['assigned_item'] or 'Pending'}\n")
    return '\n'.join(out)

@dp.message(Command('start'))
async def start(m: Message):
    await upsert_user(m.from_user.id, m.from_user.username or '', m.from_user.full_name)
    kb = InlineKeyboardBuilder()
    kb.button(text='Open Customer App', url=f'{PUBLIC_BASE_URL}/customer')
    kb.button(text='View Products', callback_data='view_products')
    kb.button(text='Purchase History', callback_data='view_history')
    kb.adjust(1)
    await m.answer('✨ <b>Welcome</b>\n\nBrowse products, check history, and open the customer app.\nUse the buttons below.', reply_markup=kb.as_markup())
    await m.answer('Menu enabled below the message field.', reply_markup=user_kb())
    if m.from_user.id == OWNER_ID:
        await m.answer('Owner shortcuts enabled.', reply_markup=owner_kb())

@dp.message(F.text == '🌐 Open App')
async def open_app(m: Message):
    await m.answer(f'Open Customer App:\n{PUBLIC_BASE_URL}/customer')

@dp.message(F.text == '🛒 Products')
async def products_cmd(m: Message):
    txt, products = await products_text()
    kb = InlineKeyboardBuilder()
    for p in products:
        kb.button(text=p['name'], url=f'{PUBLIC_BASE_URL}/customer')
    kb.adjust(2,2,2)
    await m.answer(txt, reply_markup=kb.as_markup(), parse_mode='HTML')

@dp.message(F.text == '📦 History')
async def history_cmd(m: Message):
    await m.answer(await history_text(m.from_user.id), parse_mode='HTML')

@dp.message(F.text == '🆘 Support')
async def support_cmd(m: Message):
    await m.answer('Support: @mr_shoaib_gamer\nShort help: Order, payment screenshot, verification, and delivery support.')

@dp.message(F.text == '👑 Owner Panel')
async def owner_panel(m: Message):
    if m.from_user.id != OWNER_ID:
        return
    await m.answer(f'Open Owner App:\n{PUBLIC_BASE_URL}/owner')

@dp.message(F.text == '📊 Stats')
async def stats_cmd(m: Message):
    if m.from_user.id != OWNER_ID:
        return
    async with aiosqlite.connect(DB_PATH.as_posix()) as db:
        total = (await (await db.execute('SELECT COUNT(*) c FROM orders')).fetchone())['c']
        pending = (await (await db.execute("SELECT COUNT(*) c FROM orders WHERE status='pending'")).fetchone())['c']
    await m.answer(f'Orders: {total}\nPending: {pending}')

@dp.message(F.text == '🌐 Open Owner App')
async def owner_app_open(m: Message):
    if m.from_user.id != OWNER_ID:
        return
    await m.answer(f'Open Owner App:\n{PUBLIC_BASE_URL}/owner')

@dp.callback_query(F.data == 'view_products')
async def cb_products(c: CallbackQuery):
    txt, products = await products_text()
    kb = InlineKeyboardBuilder()
    for p in products:
        kb.button(text=p['name'], url=f'{PUBLIC_BASE_URL}/customer')
    kb.adjust(2,2,2)
    await c.message.answer(txt, reply_markup=kb.as_markup(), parse_mode='HTML')
    await c.answer()

@dp.callback_query(F.data == 'view_history')
async def cb_history(c: CallbackQuery):
    await c.message.answer(await history_text(c.from_user.id), parse_mode='HTML')
    await c.answer()

async def main():
    await ensure_db()
    await dp.start_polling(bot)

if __name__ == '__main__':
    asyncio.run(main())
