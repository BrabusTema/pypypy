import asyncio
import os
import asyncpg
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

# ================= НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
MODERATOR_ID = int(os.getenv("MODERATOR_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")  # Строка подключения из Neon

REWARD_PHOTO = 10
REWARD_VIDEO = 25
PRICE_PHOTO = 3
PRICE_VIDEO = 5
# =============================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Глобальная переменная для пула соединений с базой
db_pool = None

async def init_db():
    global db_pool
    # Подключаемся к базе Neon
    db_pool = await asyncpg.create_pool(DATABASE_URL)
    
    async with db_pool.acquire() as conn:
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS users(
            tg_id BIGINT PRIMARY KEY,
            username TEXT,
            balance INT DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS media(
            id SERIAL PRIMARY KEY,
            author_id BIGINT,
            file_id TEXT,
            media_type TEXT,
            status TEXT DEFAULT 'pending',
            price INT,
            views_count INT DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS purchases(
            user_id BIGINT,
            media_id INT,
            UNIQUE(user_id, media_id)
        );
        """)

async def get_user(tg_id, username):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO users(tg_id, username) VALUES($1, $2) ON CONFLICT (tg_id) DO NOTHING",
            tg_id, username
        )
        bal = await conn.fetchval("SELECT balance FROM users WHERE tg_id=$1", tg_id)
        return bal if bal else 0

@dp.message(Command("start"))
async def start(message: types.Message):
    await get_user(message.from_user.id, message.from_user.username)
    await message.answer(
        "Привет! 👋\n\n"
        "📤 Пришли фото или видео — оно уйдёт на проверку.\n"
        "✅ Если одобрят — получишь монеты.\n"
        "🎬 /catalog — смотреть контент за монеты.\n"
        "💰 /balance — узнать баланс."
    )

@dp.message(Command("balance"))
async def balance(message: types.Message):
    bal = await get_user(message.from_user.id, message.from_user.username)
    await message.answer(f"💰 Ваш баланс: {bal} монет")

@dp.message(F.photo | F.video)
async def submit_media(message: types.Message):
    if message.photo:
        file_id = message.photo[-1].file_id
        mtype = "photo"
    else:
        file_id = message.video.file_id
        mtype = "video"

    async with db_pool.acquire() as conn:
        media_id = await conn.fetchval(
            "INSERT INTO media(author_id, file_id, media_type) VALUES($1, $2, $3) RETURNING id",
            message.from_user.id, file_id, mtype
        )

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{media_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{media_id}")
    ]])

    caption = f"Заявка #{media_id}\nОт: {message.from_user.id}\nТип: {mtype}"
    if mtype == "photo":
        await bot.send_photo(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)
    else:
        await bot.send_video(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)

    await message.answer("📤 Отправлено на проверку. Ожидайте.")

@dp.callback_query(F.data.startswith("approve:"))
async def approve(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Нет прав", show_alert=True)
    media_id = int(cb.data.split(":")[1])

    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("SELECT author_id, media_type FROM media WHERE id=$1", media_id)
        if not row: return await cb.answer("Заявка не найдена")
        
        author_id, mtype = row['author_id'], row['media_type']
        price = PRICE_PHOTO if mtype == "photo" else PRICE_VIDEO
        reward = REWARD_PHOTO if mtype == "photo" else REWARD_VIDEO

        await conn.execute("UPDATE media SET status='approved', price=$1 WHERE id=$2", price, media_id)
        await conn.execute("UPDATE users SET balance=balance+$1 WHERE tg_id=$2", reward, author_id)

    await cb.message.edit_caption(caption=f"✅ Заявка #{media_id} одобрена")
    try: await bot.send_message(author_id, f"✅ Ваш контент одобрен! +{reward} монет.")
    except: pass

@dp.callback_query(F.data.startswith("reject:"))
async def reject(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Нет прав", show_alert=True)
    media_id = int(cb.data.split(":")[1])
    async with db_pool.acquire() as conn:
        await conn.execute("UPDATE media SET status='rejected' WHERE id=$1", media_id)
    await cb.message.edit_caption(caption=f"❌ Заявка #{media_id} отклонена")

@dp.message(Command("catalog"))
async def catalog(message: types.Message):
    async with db_pool.acquire() as conn:
        items = await conn.fetch("SELECT id, media_type, price FROM media WHERE status='approved' ORDER BY id DESC LIMIT 10")
    if not items: return await message.answer("Пока нет одобренного контента 🤷")
    
    buttons = []
    for row in items:
        emoji = "🖼" if row['media_type'] == "photo" else "🎬"
        row_btns = [InlineKeyboardButton(text=f"{emoji} #{row['id']} — {row['price']} монет", callback_data=f"view:{row['id']}")]
        if message.from_user.id == MODERATOR_ID:
            row_btns.append(InlineKeyboardButton(text="🗑", callback_data=f"delete:{row['id']}"))
        buttons.append(row_btns)
        
    await message.answer("🎬 Каталог:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))

@dp.callback_query(F.data.startswith("view:"))
async def view_media(cb: types.CallbackQuery):
    media_id = int(cb.data.split(":")[1])
    user_id = cb.from_user.id

    async with db_pool.acquire() as conn:
        already = await conn.fetchval("SELECT 1 FROM purchases WHERE user_id=$1 AND media_id=$2", user_id, media_id)
        media = await conn.fetchrow("SELECT file_id, media_type, price FROM media WHERE id=$1 AND status='approved'", media_id)
        if not media: return await cb.answer("Недоступно", show_alert=True)
        
        if not already:
            bal = await conn.fetchval("SELECT balance FROM users WHERE tg_id=$1", user_id)
            if (bal or 0) < media['price']: return await cb.answer("Недостаточно монет 😢", show_alert=True)
            
            await conn.execute("UPDATE users SET balance=balance-$1 WHERE tg_id=$2", media['price'], user_id)
            await conn.execute("INSERT INTO purchases(user_id, media_id) VALUES($1, $2)", user_id, media_id)
            await conn.execute("UPDATE media SET views_count=views_count+1 WHERE id=$1", media_id)

    if media['media_type'] == "photo":
        await bot.send_photo(user_id, media['file_id'])
    else:
        await bot.send_video(user_id, media['file_id'])
    await cb.answer("Готово!")

@dp.callback_query(F.data.startswith("delete:"))
async def delete_media(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Только админ может удалять", show_alert=True)
    media_id = int(cb.data.split(":")[1])
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM media WHERE id=$1", media_id)
        await conn.execute("DELETE FROM purchases WHERE media_id=$1", media_id)
    await cb.message.edit_text(f"🗑 Контент #{media_id} удален")

async def main():
    await init_db()
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
