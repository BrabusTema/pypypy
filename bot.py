import asyncio
import aiosqlite
import os
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile

# ================= НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
MODERATOR_ID = int(os.getenv("MODERATOR_ID", "0"))
REWARD_PHOTO = 10
REWARD_VIDEO = 25
PRICE_PHOTO = 3
PRICE_VIDEO = 5
DB_PATH = "bot.db"
PHOTOS_DIR = "photos"  # Папка для фото
# =============================================

# Создаем папку для фото, если её нет
if not os.path.exists(PHOTOS_DIR):
    os.makedirs(PHOTOS_DIR)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            tg_id INTEGER PRIMARY KEY,
            username TEXT,
            balance INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS media(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            author_id INTEGER,
            filename TEXT,  -- Теперь храним имя файла, а не file_id
            media_type TEXT,
            status TEXT DEFAULT 'pending',
            price INTEGER,
            views_count INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS purchases(
            user_id INTEGER,
            media_id INTEGER,
            UNIQUE(user_id, media_id)
        );
        """)
        await db.commit()


async def get_user(tg_id, username):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO users(tg_id, username) VALUES(?,?)", (tg_id, username))
        await db.commit()
        cur = await db.execute("SELECT balance FROM users WHERE tg_id=?", (tg_id,))
        row = await cur.fetchone()
        return row[0] if row else 0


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
    # Скачиваем файл
    if message.photo:
        file_id = message.photo[-1].file_id
        mtype = "photo"
        ext = ".jpg"
    else:
        file_id = message.video.file_id
        mtype = "video"
        ext = ".mp4"

    # Уникальное имя файла
    filename = f"{message.from_user.id}_{message.message_id}{ext}"
    file_path = os.path.join(PHOTOS_DIR, filename)

    # Скачиваем
    file = await bot.get_file(file_id)
    await bot.download_file(file.file_path, file_path)

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO media(author_id, filename, media_type) VALUES(?,?,?)",
            (message.from_user.id, filename, mtype)
        )
        media_id = cur.lastrowid
        await db.commit()

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{media_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{media_id}")
    ]])

    caption = f"Заявка #{media_id}\nОт: {message.from_user.id}\nТип: {mtype}"
    
    # Отправляем модератору на проверку
    input_file = FSInputFile(file_path)
    if mtype == "photo":
        await bot.send_photo(MODERATOR_ID, input_file, caption=caption, reply_markup=kb)
    else:
        await bot.send_video(MODERATOR_ID, input_file, caption=caption, reply_markup=kb)

    await message.answer("📤 Отправлено на проверку. Ожидайте.")


# (Остальные функции approve, reject, catalog, view_media — оставляем как были, 
# но меняем file_id на filename при отправке)

@dp.callback_query(F.data.startswith("approve:"))
async def approve(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Нет прав", show_alert=True)
    media_id = int(cb.data.split(":")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT author_id, media_type FROM media WHERE id=?", (media_id,))
        row = await cur.fetchone()
        if not row: return await cb.answer("Заявка не найдена")
        author_id, mtype = row
        price = PRICE_PHOTO if mtype == "photo" else PRICE_VIDEO
        reward = REWARD_PHOTO if mtype == "photo" else REWARD_VIDEO
        await db.execute("UPDATE media SET status='approved', price=? WHERE id=?", (price, media_id))
        await db.execute("UPDATE users SET balance=balance+? WHERE tg_id=?", (reward, author_id))
        await db.commit()
    await cb.message.edit_caption(caption=f"✅ Заявка #{media_id} одобрена")
    try: await bot.send_message(author_id, f"✅ Ваш контент одобрен! +{reward} монет.")
    except: pass


    @dp.callback_query(F.data.startswith("reject:"))
async def reject(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Нет прав", show_alert=True)
    media_id = int(cb.data.split(":")[1])
    
    async with aiosqlite.connect(DB_PATH) as db:
        # Получаем имя файла, чтобы удалить его с диска
        cur = await db.execute("SELECT filename FROM media WHERE id=?", (media_id,))
        row = await cur.fetchone()
        if row:
            filename = row[0]
            file_path = os.path.join(PHOTOS_DIR, filename)
            # Удаляем файл с диска, если он есть
            if os.path.exists(file_path):
                os.remove(file_path)
        
        await db.execute("UPDATE media SET status='rejected' WHERE id=?", (media_id,))
        await db.commit()
        
    await cb.message.edit_caption(caption=f"❌ Заявка #{media_id} отклонена и файл удален")

@dp.message(Command("catalog"))
async def catalog(message: types.Message):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id, media_type, price FROM media WHERE status='approved' ORDER BY id DESC LIMIT 10")
        items = await cur.fetchall()
    if not items: return await message.answer("Пока нет одобренного контента 🤷")
    buttons = []
    for media_id, mtype, price in items:
    emoji = "🖼" if mtype == "photo" else "🎬"
    # Основная кнопка для просмотра
    row = [InlineKeyboardButton(text=f"{emoji} #{media_id} — {price} монет", callback_data=f"view:{media_id}")]
    
    # Если зашел админ, добавляем кнопку удаления 🗑
    if message.from_user.id == MODERATOR_ID:
        row.append(InlineKeyboardButton(text="🗑", callback_data=f"delete:{media_id}"))
        
    buttons.append(row)
    await message.answer("🎬 Каталог (последние 10):", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("view:"))
async def view_media(cb: types.CallbackQuery):
    media_id = int(cb.data.split(":")[1])
    user_id = cb.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM purchases WHERE user_id=? AND media_id=?", (user_id, media_id))
        already = await cur.fetchone()
        cur = await db.execute("SELECT filename, media_type, price FROM media WHERE id=? AND status='approved'", (media_id,))
        media = await cur.fetchone()
        if not media: return await cb.answer("Недоступно", show_alert=True)
        filename, mtype, price = media
        if not already:
            cur = await db.execute("SELECT balance FROM users WHERE tg_id=?", (user_id,))
            row = await cur.fetchone()
            bal = row[0] if row else 0
            if bal < price: return await cb.answer("Недостаточно монет 😢", show_alert=True)
            await db.execute("UPDATE users SET balance=balance-? WHERE tg_id=?", (price, user_id))
            await db.execute("INSERT INTO purchases(user_id, media_id) VALUES(?,?)", (user_id, media_id))
            await db.commit()


    @dp.callback_query(F.data.startswith("delete:"))
async def delete_media(cb: types.CallbackQuery):
    # Удалять может только создатель бота (админ)
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Удалять контент может только админ", show_alert=True)
        
    media_id = int(cb.data.split(":")[1])
    
    async with aiosqlite.connect(DB_PATH) as db:
        # Получаем имя файла и автора
        cur = await db.execute("SELECT filename, author_id, media_type FROM media WHERE id=?", (media_id,))
        row = await cur.fetchone()
        
        if not row:
            return await cb.answer("Контент уже удален")
            
        filename, author_id, mtype = row
        file_path = os.path.join(PHOTOS_DIR, filename)
        
        # 1. Удаляем физический файл с диска
        if os.path.exists(file_path):
            os.remove(file_path)
            
        # 2. Удаляем из базы данных
        await db.execute("DELETE FROM media WHERE id=?", (media_id,))
        await db.execute("DELETE FROM purchases WHERE media_id=?", (media_id,))
        await db.commit()
        
    await cb.message.edit_text(f"🗑 Контент #{media_id} полностью удален с сервера")
    
    # Уведомляем автора, что его контент удален (если он не сам удалил)
    try:
        await bot.send_message(author_id, f"🗑 Ваш контент #{media_id} был удален администратором.")
    except:
        pass

    file_path = os.path.join(PHOTOS_DIR, filename)
    input_file = FSInputFile(file_path)
    if mtype == "photo":
        await bot.send_photo(user_id, input_file)
    else:
        await bot.send_video(user_id, input_file)
    await cb.answer("Готово!")

async def main():
    await init_db()
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
