import os
import sqlite3
import logging
import sys
from datetime import datetime
from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    FSInputFile
)
from aiogram.filters import CommandStart, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# ---------- SETTINGS ----------
# ⚠️ TERMUX TESTING KE LIYE DIRECT VALUES (GITHUB PAR UPLOAD KARTE WAQT ISKO os.getenv SE REPLACE KAREIN)
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
QR_IMAGE = "qr_code.png"
FILES_DIR = "files"

logging.basicConfig(level=logging.INFO)

# ---------- DATABASE ----------
conn = sqlite3.connect("shop.db", check_same_thread=False)
cur = conn.cursor()

cur.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    balance REAL DEFAULT 0
)
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    price REAL,
    file_path TEXT,
    is_sold INTEGER DEFAULT 0,
    category TEXT DEFAULT 'other',
    preview_photo TEXT,
    text_content TEXT
)
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    product_id INTEGER,
    time TEXT
)
""")
cur.execute("""
CREATE TABLE IF NOT EXISTS deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    amount REAL,
    utr TEXT,
    status TEXT DEFAULT 'pending',
    time TEXT
)
""")
conn.commit()

# --- FIX: Auto-Update Old Database ---
try:
    cur.execute("SELECT is_sold, category, preview_photo, text_content FROM products LIMIT 1")
except sqlite3.OperationalError:
    for col, definition in [("is_sold", "INTEGER DEFAULT 0"), ("category", "TEXT DEFAULT 'other'"), 
                            ("preview_photo", "TEXT"), ("text_content", "TEXT")]:
        try:
            cur.execute(f"ALTER TABLE products ADD COLUMN {col} {definition}")
        except sqlite3.OperationalError:
            pass
    conn.commit()
    logging.info("Database updated with new columns.")

# ---------- BOT SETUP ----------
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)

os.makedirs(FILES_DIR, exist_ok=True)

# ---------- STATES ----------
class UserStates(StatesGroup):
    waiting_utr = State()
    waiting_amount = State()

class AdminStates(StatesGroup):
    add_details = State()    
    add_price = State()
    add_delivery = State()   
    edit_price_new = State()
    broadcast_msg = State()
    waiting_db_restore = State() 

# ---------- HELPERS ----------
def ensure_user(uid, username):
    cur.execute("INSERT OR IGNORE INTO users(user_id, username) VALUES(?,?)", (uid, username))
    conn.commit()

def get_balance(uid):
    cur.execute("SELECT balance FROM users WHERE user_id=?", (uid,))
    r = cur.fetchone()
    return r[0] if r else 0

def update_balance(uid, amount):
    cur.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (amount, uid))
    conn.commit()

def get_products_by_category(category):
    cur.execute("SELECT id, name, price, preview_photo FROM products WHERE is_sold = 0 AND category = ?", (category,))
    return cur.fetchall()

def get_product(pid):
    cur.execute("SELECT * FROM products WHERE id=?", (pid,))
    return cur.fetchone()

# ---------- KEYBOARDS ----------
def main_menu(user_id):
    kb = [
        [InlineKeyboardButton(text="📘 Facebook Accounts", callback_data="cat_facebook")],
        [InlineKeyboardButton(text="📸 Instagram Accounts", callback_data="cat_instagram")],
        [InlineKeyboardButton(text="💰 My Balance", callback_data="balance"),
         InlineKeyboardButton(text="💳 Add Balance", callback_data="add_balance")],
        [InlineKeyboardButton(text="📦 My Purchases", callback_data="my_purchases")],
        [InlineKeyboardButton(text="📞 Support", callback_data="support")]
    ]
    if user_id == ADMIN_ID:
        kb.append([InlineKeyboardButton(text="⚙️ Admin Panel", callback_data="admin")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

def admin_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Add FB Account", callback_data="admin_add_fb")],
        [InlineKeyboardButton(text="➕ Add IG Account", callback_data="admin_add_ig")],
        [InlineKeyboardButton(text="📘 Manage FB Accounts", callback_data="admin_list_fb")],
        [InlineKeyboardButton(text="📸 Manage IG Accounts", callback_data="admin_list_ig")],
        [InlineKeyboardButton(text="🧾 Sale History", callback_data="admin_history")],
        [InlineKeyboardButton(text="📊 Stats & Sales", callback_data="admin_stats")],
        [InlineKeyboardButton(text="📢 Broadcast Message", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="💾 Backup DB", callback_data="admin_backup"),
         InlineKeyboardButton(text="🔄 Restore DB", callback_data="admin_restore")],
        [InlineKeyboardButton(text="🔙 Back", callback_data="back_main")],
    ])

def manage_product_kb(pid):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Change Price", callback_data=f"editprice_{pid}")],
        [InlineKeyboardButton(text="🗑️ Delete Product", callback_data=f"delprod_{pid}")],
        [InlineKeyboardButton(text="🔙 Back to Admin Panel", callback_data="admin")]
    ])

def cancel_kb(dest="back_main"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Cancel / Back", callback_data=dest)]
    ])

def amounts_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="₹199", callback_data="amt_199"), 
         InlineKeyboardButton(text="₹399", callback_data="amt_399")],
        [InlineKeyboardButton(text="₹499", callback_data="amt_499"), 
         InlineKeyboardButton(text="₹1000", callback_data="amt_1000")],
        [InlineKeyboardButton(text="💬 Custom Amount", callback_data="amt_custom")],
        [InlineKeyboardButton(text="🔙 Back", callback_data="back_main")]
    ])

# ---------- START ----------
@router.message(CommandStart())
async def start(msg: Message):
    ensure_user(msg.from_user.id, msg.from_user.username or "")
    await msg.answer(
        f"👋 Welcome <b>{msg.from_user.first_name}</b>!\n\n"
        "Yahan se aap unique accounts khareed sakte hain.\n\n"
        "📘 <b>Facebook Accounts</b> - FB ID khareedein\n"
        "📸 <b>Instagram Accounts</b> - Insta ID khareedein\n"
        "💰 <b>Balance</b> - apna balance dekhein\n"
        "💳 <b>Add Balance</b> - balance add karein",
        reply_markup=main_menu(msg.from_user.id),
        parse_mode="HTML"
    )

# ---------- SHOW PRODUCTS (CATEGORY WISE) ----------
@router.callback_query(F.data.startswith("cat_"))
async def show_category_products(cb: CallbackQuery):
    category = cb.data.split("_")[1]
    prods = get_products_by_category(category)
    
    title = "📘 <b>Available Facebook Accounts:</b>" if category == "facebook" else "📸 <b>Available Instagram Accounts:</b>"
    
    if not prods:
        await cb.message.edit_text(
            f"❌ Koi {category.capitalize()} account available nahi hai abhi. Sab bik gaye hain!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_main")]])
        )
        return
        
    await cb.message.edit_text(title, parse_mode="HTML")
    
    for pid, name, price, photo in prods:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💵 Buy Now", callback_data=f"buy_{pid}")]
        ])
        
        if photo:
            try:
                await cb.message.answer_photo(
                    photo,
                    caption=f"📦 <b>{name}</b>\n💰 Price: ₹{price}",
                    reply_markup=kb,
                    parse_mode="HTML"
                )
            except Exception:
                await cb.message.answer_document(
                    photo,
                    caption=f"📦 <b>{name}</b>\n💰 Price: ₹{price}",
                    reply_markup=kb,
                    parse_mode="HTML"
                )
        else:
            await cb.message.answer(
                f"📦 <b>{name}</b>\n💰 Price: ₹{price}",
                reply_markup=kb,
                parse_mode="HTML"
            )
    await cb.answer()

# ---------- BUY PRODUCT ----------
@router.callback_query(F.data.startswith("buy_"))
async def buy_product(cb: CallbackQuery):
    pid = int(cb.data.split("_")[1])
    prod = get_product(pid)
    
    if not prod or prod[4] == 1:
        await cb.answer("❌ Yeh product abhi bik chuka hai!", show_alert=True)
        return

    _, name, price, file_path, _is_sold, _cat, _photo, text_content = prod
    balance = get_balance(cb.from_user.id)

    if balance < price:
        short = price - balance
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💳 Add Balance", callback_data="add_balance")],
            [InlineKeyboardButton(text="🔙 Back", callback_data="back_main")]
        ])
        await cb.message.answer(
            f"❌ <b>Insufficient Balance</b>\n\n"
            f"📦 {name}\n💰 Price: ₹{price}\n"
            f"💼 Your Balance: ₹{balance}\n"
            f"➖ Need: ₹{short}\n\n"
            f"Pehle balance add karein.",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()
        return

    update_balance(cb.from_user.id, -price)
    cur.execute("UPDATE products SET is_sold = 1 WHERE id=?", (pid,))
    cur.execute("INSERT INTO purchases(user_id, product_id, time) VALUES(?,?,?)",
                (cb.from_user.id, pid, datetime.now().isoformat()))
    conn.commit()

    if file_path and os.path.exists(file_path):
        try:
            await cb.message.answer_document(
                FSInputFile(file_path),
                caption=f"✅ <b>Purchase Successful!</b>\n\n📦 {name}\n💰 Paid: ₹{price}\n\nThank you! 🙏",
                parse_mode="HTML"
            )
        except Exception:
            await cb.message.answer_photo(
                FSInputFile(file_path),
                caption=f"✅ <b>Purchase Successful!</b>\n\n📦 {name}\n💰 Paid: ₹{price}\n\nThank you! 🙏",
                parse_mode="HTML"
            )
    elif text_content:
        await cb.message.answer(
            f"✅ <b>Purchase Successful!</b>\n\n📦 {name}\n💰 Paid: ₹{price}\n\n"
            f"📝 <b>Your Details:</b>\n<code>{text_content}</code>\n\nThank you! 🙏",
            parse_mode="HTML"
        )
    else:
        await cb.message.answer(f"⚠️ Details missing. Admin ko contact karein.\nPurchase ID: #{pid}")

    await bot.send_message(
        ADMIN_ID,
        f"🛍️ <b>New Sale!</b>\n\n"
        f"👤 User: {cb.from_user.full_name}\n"
        f"📦 Product: {name[:30]}...\n"
        f"💰 Price: ₹{price}",
        parse_mode="HTML"
    )
    
    await cb.message.answer(
        f"✅ Aapne <b>{name[:30]}...</b> khareed liya hai! Details upar bhej di gayi hain.\n\nYeh product ab sold out ho gaya hai.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_main")]]),
        parse_mode="HTML"
    )
    await cb.answer("✅ Purchase successful!")

# ---------- MY PURCHASES ----------
@router.callback_query(F.data == "my_purchases")
async def my_purchases(cb: CallbackQuery):
    cur.execute("""
        SELECT p.name, p.price, pr.time 
        FROM purchases pr 
        JOIN products p ON pr.product_id = p.id 
        WHERE pr.user_id = ?
    """, (cb.from_user.id,))
    purchases = cur.fetchall()
    
    if not purchases:
        await cb.message.edit_text("📦 Aapne abhi tak kuch nahi khareeda hai.", reply_markup=main_menu(cb.from_user.id))
        return

    txt = "📦 <b>Aapki Khareedi Hui Files:</b>\n\n"
    for name, price, time in purchases:
        date = time.split("T")[0]
        txt += f"✅ {name[:30]}... - ₹{price} ({date})\n"
        
    await cb.message.edit_text(txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Back", callback_data="back_main")]
    ]), parse_mode="HTML")
    await cb.answer()

# ---------- BALANCE ----------
@router.callback_query(F.data == "balance")
async def show_balance(cb: CallbackQuery):
    bal = get_balance(cb.from_user.id)
    await cb.message.edit_text(
        f"💰 <b>Your Balance:</b> ₹{bal}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💳 Add Balance", callback_data="add_balance")],
            [InlineKeyboardButton(text="🔙 Back", callback_data="back_main")]
        ]),
        parse_mode="HTML"
    )
    await cb.answer()

# ---------- ADD BALANCE ----------
@router.callback_query(F.data == "add_balance")
async def add_balance(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text(
        "💳 <b>Add Balance</b>\n\n"
        "Niche se amount select karein ya Custom amount likhein:",
        reply_markup=amounts_kb(),
        parse_mode="HTML"
    )
    await cb.answer()

@router.callback_query(F.data.startswith("amt_"))
async def process_amount(cb: CallbackQuery, state: FSMContext):
    amount_str = cb.data.split("_")[1]
    
    if amount_str == "custom":
        await state.set_state(UserStates.waiting_amount)
        await cb.message.edit_text(
            "💬 <b>Custom Amount</b>\n\nKitne rupees add karne hain? Sirf number likhein (e.g. 100):",
            reply_markup=cancel_kb("add_balance"),
            parse_mode="HTML"
        )
        await cb.answer()
        return

    amt = float(amount_str)
    await state.update_data(amount=amt)
    
    # FIX: Check if QR code was actually sent before asking for UTR
    success = await show_qr_code(cb.message, amt)
    
    if success:
        await state.set_state(UserStates.waiting_utr)
    else:
        await state.clear() # Clear state if QR fails
        
    await cb.answer()

@router.message(UserStates.waiting_amount)
async def ask_amount(msg: Message, state: FSMContext):
    try:
        amt = float(msg.text.strip())
        if amt <= 0:
            raise ValueError
    except:
        await msg.answer("❌ Valid amount likhein (e.g. 100)", reply_markup=cancel_kb("add_balance"))
        return

    await state.update_data(amount=amt)
    
    # FIX: Check if QR code was actually sent before asking for UTR
    success = await show_qr_code(msg, amt)
    
    if success:
        await state.set_state(UserStates.waiting_utr)
    else:
        await state.clear()

# FIX: Function now returns True if QR sent successfully, False otherwise
async def show_qr_code(message: Message, amt: float) -> bool:
    qr_file = None
    for ext in ["png", "jpg", "jpeg", "PNG", "JPG", "JPEG"]:
        if os.path.exists(f"qr_code.{ext}"):
            qr_file = f"qr_code.{ext}"
            break

    if qr_file:
        try:
            await message.answer_photo(
                FSInputFile(qr_file),
                caption=(
                    f"💰 <b>Amount:</b> ₹{amt}\n\n"
                    f"📱 Upar QR scan karke payment karein.\n\n"
                    f"Payment ke baad <b>UTR number</b> bhejein.\n"
                    f"(UTR 12-digit number hota hai)"
                ),
                parse_mode="HTML"
            )
        except Exception:
            await message.answer("⚠️ QR File me error hai. Admin se contact karein.", reply_markup=cancel_kb("back_main"))
            return False
    else:
        await message.answer("⚠️ QR not configured. Admin se contact karein.", reply_markup=cancel_kb("back_main"))
        return False # Return False if file doesn't exist

    # Only ask for UTR if QR was successfully sent
    await message.answer("🔢 Ab apna UTR number bhejein:", reply_markup=cancel_kb("back_main"))
    return True

@router.message(UserStates.waiting_utr)
async def receive_utr(msg: Message, state: FSMContext):
    utr = msg.text.strip()
    if len(utr) < 8:
        await msg.answer("❌ Invalid UTR. Sahi UTR bhejein (kam se kam 8 digits).", reply_markup=cancel_kb("back_main"))
        return

    data = await state.get_data()
    amt = data.get("amount", 0)

    cur.execute("INSERT INTO deposits(user_id, amount, utr, time) VALUES(?,?,?,?)", (msg.from_user.id, amt, utr, datetime.now().isoformat()))
    conn.commit()
    dep_id = cur.lastrowid
    await state.clear()

    await msg.answer(
        f"✅ <b>Payment Request Submitted!</b>\n\n"
        f"💰 Amount: ₹{amt}\n"
        f"🔢 UTR: <code>{utr}</code>\n"
        f"🆔 Request ID: #{dep_id}\n\n"
        f"Admin verify karega aur balance add hoga. Please wait...",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_main")]]),
        parse_mode="HTML"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Approve", callback_data=f"approve_{dep_id}"),
         InlineKeyboardButton(text="❌ Reject", callback_data=f"reject_{dep_id}")]
    ])
    await bot.send_message(
        ADMIN_ID,
        f"🔔 <b>New Deposit Request</b>\n\n"
        f"👤 User: {msg.from_user.full_name} (@{msg.from_user.username})\n"
        f"🆔 UserID: <code>{msg.from_user.id}</code>\n"
        f"💰 Amount: ₹{amt}\n"
        f"🔢 UTR: <code>{utr}</code>\n"
        f"🆔 Request: #{dep_id}",
        reply_markup=kb,
        parse_mode="HTML"
    )

# ---------- ADMIN APPROVE / REJECT ----------
@router.callback_query(F.data.startswith("approve_"))
async def approve_deposit(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("Not allowed", show_alert=True)
        return
    dep_id = int(cb.data.split("_")[1])
    cur.execute("SELECT user_id, amount, status FROM deposits WHERE id=?", (dep_id,))
    row = cur.fetchone()
    if not row:
        await cb.answer("Not found", show_alert=True)
        return
    uid, amt, status = row
    if status != "pending":
        await cb.answer("Already processed", show_alert=True)
        return

    cur.execute("UPDATE deposits SET status='approved' WHERE id=?", (dep_id,))
    update_balance(uid, amt)
    await cb.message.edit_text(cb.message.html_text + "\n\n✅ <b>Approved</b>", parse_mode="HTML")
    await bot.send_message(uid, f"✅ Aapka ₹{amt} balance add ho gaya! 🎉")
    await cb.answer("Approved")

@router.callback_query(F.data.startswith("reject_"))
async def reject_deposit(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("Not allowed", show_alert=True)
        return
    dep_id = int(cb.data.split("_")[1])
    cur.execute("SELECT user_id, amount FROM deposits WHERE id=?", (dep_id,))
    row = cur.fetchone()
    if not row:
        await cb.answer("Not found", show_alert=True)
        return
    uid, amt = row
    cur.execute("UPDATE deposits SET status='rejected' WHERE id=?", (dep_id,))
    conn.commit()
    await cb.message.edit_text(cb.message.html_text + "\n\n❌ <b>Rejected</b>", parse_mode="HTML")
    await bot.send_message(uid, f"❌ Aapka ₹{amt} deposit reject ho gaya. Admin se contact karein.")
    await cb.answer("Rejected")

# ---------- SUPPORT ----------
@router.callback_query(F.data == "support")
async def support(cb: CallbackQuery):
    await cb.message.edit_text(
        "📞 <b>Support</b>\n\nKisi bhi problem ke liye admin se contact karein:\n"
        f"👤 Admin: @encxps\n", 
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back to Menu", callback_data="back_main")]
        ]),
        parse_mode="HTML"
    )
    await cb.answer()

# ---------- ADMIN PANEL ----------
@router.callback_query(F.data == "admin")
async def admin_panel(cb: CallbackQuery, state: FSMContext):
    await state.clear() 
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("Not allowed", show_alert=True)
        return
    await cb.message.edit_text("⚙️ <b>Admin Panel</b>", reply_markup=admin_menu(), parse_mode="HTML")
    await cb.answer()

# --- Add FB Account ---
@router.callback_query(F.data == "admin_add_fb")
async def admin_add_fb(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    await state.update_data(category="facebook")
    await state.set_state(AdminStates.add_details)
    await cb.message.edit_text("📝 <b>Facebook Account Details</b>\n\nAccount ki details (Text) ya Screenshot/Image (Photo ya File) bhejein.", reply_markup=cancel_kb("admin"), parse_mode="HTML")
    await cb.answer()

# --- Add IG Account ---
@router.callback_query(F.data == "admin_add_ig")
async def admin_add_ig(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    await state.update_data(category="instagram")
    await state.set_state(AdminStates.add_details)
    await cb.message.edit_text("📝 <b>Instagram Account Details</b>\n\nAccount ki details (Text) ya Screenshot/Image (Photo ya File) bhejein.", reply_markup=cancel_kb("admin"), parse_mode="HTML")
    await cb.answer()

# Handle Photo, Document, or Text for Details
@router.message(AdminStates.add_details)
async def admin_details(msg: Message, state: FSMContext):
    if msg.photo:
        photo_id = msg.photo[-1].file_id
        caption = msg.caption or "Account Details"
        await state.update_data(name=caption, preview_photo=photo_id)
    elif msg.document:
        if msg.document.mime_type and msg.document.mime_type.startswith("image/"):
            photo_id = msg.document.file_id
            caption = msg.caption or "Account Details"
            await state.update_data(name=caption, preview_photo=photo_id)
        else:
            await msg.answer("❌ Kripya image file (JPG/PNG) ya text bhejein.", reply_markup=cancel_kb("admin"))
            return
    elif msg.text:
        await state.update_data(name=msg.text, preview_photo=None)
    else:
        await msg.answer("❌ Kripya text ya image bhejein.", reply_markup=cancel_kb("admin"))
        return
        
    await state.set_state(AdminStates.add_price)
    await msg.answer("💰 Price (₹) likhein:", reply_markup=cancel_kb("admin"))

@router.message(AdminStates.add_price)
async def admin_price(msg: Message, state: FSMContext):
    try:
        price = float(msg.text)
    except:
        await msg.answer("❌ Valid number likhein", reply_markup=cancel_kb("admin"))
        return
    await state.update_data(price=price)
    await state.set_state(AdminStates.add_delivery)
    await msg.answer("📎 <b>Delivery Details</b>\n\nAb File (Document/Image) bhejein YA Account ka Password/Email (Text) type karke bhejein:", reply_markup=cancel_kb("admin"), parse_mode="HTML")

# Handle Document, Photo, or Text for Delivery
@router.message(AdminStates.add_delivery)
async def admin_delivery(msg: Message, state: FSMContext):
    data = await state.get_data()
    category = data.get("category", "other")
    name = data.get("name")
    price = data.get("price")
    preview_photo = data.get("preview_photo")
    
    file_path = None
    text_content = None

    if msg.document:
        file_id = msg.document.file_id
        fname = msg.document.file_name
        file_path = os.path.join(FILES_DIR, f"{file_id}_{fname}")
        tg_file = await bot.get_file(file_id)
        await bot.download_file(tg_file.file_path, file_path)
    elif msg.photo:
        file_id = msg.photo[-1].file_id
        fname = f"{file_id}.jpg"
        file_path = os.path.join(FILES_DIR, fname)
        tg_file = await bot.get_file(file_id)
        await bot.download_file(tg_file.file_path, file_path)
    elif msg.text:
        text_content = msg.text
    else:
        await msg.answer("❌ Kripya File, Photo ya Text bhejein.", reply_markup=cancel_kb("admin"))
        return

    cur.execute("INSERT INTO products(name, price, file_path, is_sold, category, preview_photo, text_content) VALUES(?,?,?, 0, ?, ?, ?)", 
                (name, price, file_path, category, preview_photo, text_content))
    conn.commit()
    await state.clear()
    
    await msg.answer(
        f"✅ {category.capitalize()} Product add ho gaya: <b>{name[:50]}...</b>\nAb yeh bikne ke liye ready hai!", 
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Back to Admin Panel", callback_data="admin")]]),
        parse_mode="HTML"
    )

# --- Admin View & Manage Products ---
@router.callback_query(F.data.startswith("admin_list_"))
async def admin_list_category(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        return
    category = cb.data.split("_")[2] 
    db_category = "facebook" if category == "fb" else "instagram"
    
    prods = get_products_by_category(db_category)
    title = "📘 <b>Unsold Facebook Accounts:</b>" if db_category == "facebook" else "📸 <b>Unsold Instagram Accounts:</b>"
    
    if not prods:
        await cb.message.edit_text(f"Koi unsold {db_category.capitalize()} product nahi hai. Sab bik gaye!", reply_markup=admin_menu())
        return
        
    await cb.message.edit_text(title, parse_mode="HTML")
    for pid, name, price, photo in prods:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"{name[:20]}... (₹{price})", callback_data=f"manage_{pid}")]
        ])
        await cb.message.answer("👇", reply_markup=kb)
        
    await cb.message.answer("🔙 Back to Panel", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Back", callback_data="admin")]
    ]))
    await cb.answer()

@router.callback_query(F.data.startswith("manage_"))
async def manage_product(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        return
    pid = int(cb.data.split("_")[1])
    prod = get_product(pid)
    if not prod or prod[4] == 1:
        await cb.answer("Yeh product pehle hi bik chuka hai ya mila nahi!", show_alert=True)
        return
    _, name, price, _, is_sold, cat, _, _ = prod
         
    await cb.message.edit_text(
        f"📦 <b>{name[:50]}...</b>\nCategory: {cat.capitalize()}\n💰 Price: ₹{price}\n\nKya karna hai?",
        reply_markup=manage_product_kb(pid),
        parse_mode="HTML"
    )
    await cb.answer()

# --- Edit Price ---
@router.callback_query(F.data.startswith("editprice_"))
async def edit_price(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    pid = int(cb.data.split("_")[1])
    await state.update_data(edit_pid=pid)
    await state.set_state(AdminStates.edit_price_new)
    await cb.message.edit_text("💰 Naya price (₹) likhein:", reply_markup=cancel_kb("admin"))
    await cb.answer()

@router.message(AdminStates.edit_price_new)
async def save_new_price(msg: Message, state: FSMContext):
    try:
        new_price = float(msg.text)
    except:
        await msg.answer("❌ Valid number likhein", reply_markup=cancel_kb("admin"))
        return
    data = await state.get_data()
    pid = data["edit_pid"]
    cur.execute("UPDATE products SET price=? WHERE id=?", (new_price, pid))
    conn.commit()
    await state.clear()
    await msg.answer(f"✅ Price update ho gaya: ₹{new_price}", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Admin Panel", callback_data="admin")]]))

# --- Delete Product ---
@router.callback_query(F.data.startswith("delprod_"))
async def delete_product(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        return
    pid = int(cb.data.split("_")[1])
    cur.execute("DELETE FROM products WHERE id=?", (pid,))
    conn.commit()
    await cb.message.edit_text("🗑️ Product delete ho gaya!", reply_markup=admin_menu())

# --- Admin Sale History ---
@router.callback_query(F.data == "admin_history")
async def admin_history(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        return
    cur.execute("""
        SELECT u.user_id, p.name, p.price, pr.time, p.category 
        FROM purchases pr 
        JOIN products p ON pr.product_id = p.id 
        JOIN users u ON pr.user_id = u.user_id
        ORDER BY pr.id DESC LIMIT 20
    """)
    history = cur.fetchall()
    
    if not history:
        await cb.message.edit_text("Abhi tak koi sale nahi hui.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Back", callback_data="admin")]
        ]))
        return

    txt = "🧾 <b>Recent Sales (Top 20):</b>\n\n"
    for uid, pname, price, time, cat in history:
        date = time.split("T")[0]
        emoji = "📘" if cat == "facebook" else "📸" if cat == "instagram" else "📦"
        txt += f"👤 User ID: <code>{uid}</code>\n{emoji} {pname[:20]}... - ₹{price} ({date})\n\n"
        
    await cb.message.edit_text(txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Back", callback_data="admin")]
    ]), parse_mode="HTML")
    await cb.answer()

# --- Admin Stats ---
@router.callback_query(F.data == "admin_stats")
async def admin_stats(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        return
    cur.execute("SELECT COUNT(*) FROM users")
    total_users = cur.fetchone()[0]
    
    cur.execute("SELECT COUNT(*), SUM(amount) FROM deposits WHERE status='approved'")
    dep_data = cur.fetchone()
    total_deposits = dep_data[0] or 0
    total_revenue = dep_data[1] or 0
    
    cur.execute("SELECT COUNT(*) FROM purchases")
    total_sales = cur.fetchone()[0]

    text = (
        f"📊 <b>Bot Statistics</b>\n\n"
        f"👥 Total Users: <b>{total_users}</b>\n"
        f"💰 Total Revenue: <b>₹{total_revenue}</b>\n"
        f"🧾 Total Deposits: <b>{total_deposits}</b>\n"
        f"🛍️ Total Files Sold: <b>{total_sales}</b>\n"
    )
    await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Back", callback_data="admin")]
    ]), parse_mode="HTML")
    await cb.answer()

# --- Broadcast ---
@router.callback_query(F.data == "admin_broadcast")
async def admin_broadcast(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    await state.set_state(AdminStates.broadcast_msg)
    await cb.message.edit_text("📢 Sabhi users ko bhejne ke liye message likhein:", reply_markup=cancel_kb("admin"))
    await cb.answer()

@router.message(AdminStates.broadcast_msg)
async def send_broadcast(msg: Message, state: FSMContext):
    await state.clear()
    cur.execute("SELECT user_id FROM users")
    users = cur.fetchall()
    success = 0
    fail = 0
    status_msg = await msg.answer("⏳ Sending broadcast...")
    
    for (uid,) in users:
        try:
            await bot.send_message(uid, f"📢 <b>Admin Message:</b>\n\n{msg.text}", parse_mode="HTML")
            success += 1
        except:
            fail += 1
            
    await status_msg.edit_text(
        f"✅ Broadcast sent!\n\nSuccess: {success}\nFailed: {fail}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Back to Admin Panel", callback_data="admin")]])
    )

# --- Download Database Backup ---
@router.callback_query(F.data == "admin_backup")
async def admin_backup(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        return
    if os.path.exists("shop.db"):
        await cb.message.answer_document(
            FSInputFile("shop.db"),
            caption="💾 <b>Database Backup</b>\n\nYeh aapki puri shop.db file hai. Isko safe rakhein!",
            parse_mode="HTML"
        )
    else:
        await cb.answer("❌ Database file nahi mili.", show_alert=True)
    await cb.answer()

# --- Restore Database ---
@router.callback_query(F.data == "admin_restore")
async def admin_restore(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    await state.set_state(AdminStates.waiting_db_restore)
    await cb.message.edit_text(
        "🔄 <b>Restore Database</b>\n\n"
        "Kripya apni purani <b>shop.db</b> file (document) bhejein.\n\n"
        "<i>⚠️ Dhyan dein: Yeh aapke current data ko permanently replace kar dega!</i>",
        reply_markup=cancel_kb("admin"),
        parse_mode="HTML"
    )
    await cb.answer()

@router.message(AdminStates.waiting_db_restore, F.document)
async def receive_db_restore(msg: Message, state: FSMContext):
    global conn, cur 
    
    if not msg.document.file_name.endswith(".db"):
        await msg.answer("❌ Kripya sirf `.db` file bhejein.", reply_markup=cancel_kb("admin"))
        return

    status_msg = await msg.answer("⏳ Database restore ho raha hai, kripya wait karein...")
    
    try:
        conn.close()

        file_id = msg.document.file_id
        tg_file = await bot.get_file(file_id)
        temp_path = "temp_new_shop.db"
        await bot.download_file(tg_file.file_path, temp_path)

        if os.path.exists("shop.db"):
            os.remove("shop.db")
        os.rename(temp_path, "shop.db")

        await status_msg.edit_text(
            "✅ <b>Database Successfully Restored!</b>\n\n"
            "Ab bot khud ko restart kar raha hai taaki naya data load ho sake. Kripya 10-15 seconds wait karein aur phir /start dabayein.",
            parse_mode="HTML"
        )
        
        await state.clear()
        sys.exit(0) 

    except Exception as e:
        logging.error(f"Restore Error: {e}")
        await status_msg.edit_text(
            f"❌ <b>Restore Failed!</b>\n\nError: {e}\n\nAapko manually redeploy karna padega.",
            parse_mode="HTML"
        )
        conn = sqlite3.connect("shop.db", check_same_thread=False)
        cur = conn.cursor()

@router.callback_query(F.data == "back_main")
async def back_main(cb: CallbackQuery, state: FSMContext):
    await state.clear() 
    await cb.message.edit_text(
        f"👋 Welcome <b>{cb.from_user.first_name}</b>!\n\n"
        "Yahan se aap unique accounts khareed sakte hain.\n\n"
        "📘 <b>Facebook Accounts</b> - FB ID khareedein\n"
        "📸 <b>Instagram Accounts</b> - Insta ID khareedein\n"
        "💰 <b>Balance</b> - apna balance dekhein\n"
        "💳 <b>Add Balance</b> - balance add karein",
        reply_markup=main_menu(cb.from_user.id),
        parse_mode="HTML"
    )
    await cb.answer()

# ---------- RUN ----------
async def main():
    print("🤖 Bot starting...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
