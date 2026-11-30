import asyncio
import os
import asyncpg
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

# ================= НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
MODERATOR_ID = int(os.getenv("MODERATOR_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")

REWARD_PHOTO = 10
REWARD_VIDEO = 25
PRICE_PHOTO = 3
PRICE_VIDEO = 5
# =============================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
db_pool = None

# Состояния для отправки фото
class MediaForm(StatesGroup):
    waiting_for_genre = State()

# --- ИНИЦИАЛИЗАЦИЯ БАЗЫ ---
async def init_db():
    global db_pool
    db_pool = await asyncpg.create_pool(DATABASE_URL)

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---
async def get_user(tg_id, username, first_name):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO users(tg_id, username, first_name) VALUES($1, $2, $3) ON CONFLICT (tg_id) DO UPDATE SET username=$2, first_name=$3",
            tg_id, username, first_name
        )
        user = await conn.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg_id)
        return user

# --- ГЛАВНОЕ МЕНЮ ---
def main_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="profile")],
        [InlineKeyboardButton(text="🎬 Смотреть каталог", callback_data="catalog")],
        [InlineKeyboardButton(text="📤 Загрузить контент", callback_data="upload")],
        [InlineKeyboardButton(text="🆘 Поддержка", url="https://t.me/your_support")]
    ])

@dp.message(Command("start"))
async def start(message: types.Message):
    await get_user(message.from_user.id, message.from_user.username, message.from_user.first_name)
    await message.answer(
        f"Привет, {message.from_user.first_name}! 👋\n"
        "Добро пожаловать на платформу.\n\n"
        "Выбери действие на клавиатуре ниже:",
        reply_markup=main_menu_kb()
    )

# --- ЛИЧНЫЙ ПРОФИЛЬ ---
@dp.callback_query(F.data == "profile")
async def show_profile(cb: types.CallbackQuery):
    user = await get_user(cb.from_user.id, cb.from_user.username, cb.from_user.first_name)
    
    # Считаем, сколько у пользователя загружено (одобренных)
    async with db_pool.acquire() as conn:
        approved_count = await conn.fetchval("SELECT COUNT(*) FROM media WHERE author_id=$1 AND status='approved'", cb.from_user.id)
    
    text = (
        f"👤 **Личный профиль**\n\n"
        f"🆔 Ваш ID: `{user['tg_id']}`\n"
        f"💰 Баланс: **{user['balance']} монет**\n"
        f"📅 Дата регистрации: {user['created_at'].strftime('%d.%m.%Y')}\n"
        f"📸 Загружено контента: **{approved_count}** шт.\n\n"
        "Здесь ты можешь посмотреть свой баланс и загруженный контент."
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💰 Пополнить баланс", callback_data="topup")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]
    ])
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")

@dp.callback_query(F.data == "back_to_menu")
async def back_to_menu(cb: types.CallbackQuery):
    await cb.message.edit_text("Главное меню:", reply_markup=main_menu_kb())

# --- ЗАГРУЗКА КОНТЕНТА (С ВЫБОРОМ ЖАНРА) ---
@dp.callback_query(F.data == "upload")
async def start_upload(cb: types.CallbackQuery):
    await cb.message.answer("📤 Отправь мне фото или видео, которое хочешь загрузить на проверку.")
    await cb.answer()

# Ловим фото/видео и спрашиваем жанр
@dp.message(F.photo | F.video)
async def ask_genre(message: types.Message, state: FSMContext):
    # Сохраняем file_id и тип во временную память
    if message.photo:
        file_id = message.photo[-1].file_id
        mtype = "photo"
    else:
        file_id = message.video.file_id
        mtype = "video"
    
    await state.update_data(file_id=file_id, media_type=mtype)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👦 Мальчики", callback_data="set_genre_boys")],
        [InlineKeyboardButton(text="👧 Девочки", callback_data="set_genre_girls")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="back_to_menu")]
    ])
    
    await message.answer("Выбери жанр, к которому относится этот контент:", reply_markup=kb)
    await state.set_state(MediaForm.waiting_for_genre)

# Пользователь выбрал жанр
@dp.callback_query(MediaForm.waiting_for_genre, F.data.startswith("set_genre_"))
async def process_genre(cb: types.CallbackQuery, state: FSMContext):
    genre = cb.data.split("_")[2]  # boys или girls
    data = await state.get_data()
    file_id = data['file_id']
    mtype = data['media_type']
    
    async with db_pool.acquire() as conn:
        media_id = await conn.fetchval(
            "INSERT INTO media(author_id, file_id, media_type, genre) VALUES($1, $2, $3, $4) RETURNING id",
            cb.from_user.id, file_id, mtype, genre
        )
    
    # Отправляем модератору
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{media_id}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{media_id}")
    ]])
    
    genre_ru = "Мальчики" if genre == "boys" else "Девочки"
    caption = f"Заявка #{media_id}\nОт: {cb.from_user.id}\nТип: {mtype}\nЖанр: {genre_ru}"
    
    if mtype == "photo":
        await bot.send_photo(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)
    else:
        await bot.send_video(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)
    
    await cb.message.edit_text("📤 Отправлено на проверку. Ожидайте одобрения!")
    await state.clear()

# --- РАЗДЕЛ "СМОТРЕТЬ" (КАТАЛОГ С ВЫБОРОМ ЖАНРА) ---
@dp.callback_query(F.data == "catalog")
async def catalog_menu(cb: types.CallbackQuery):
    text = (
        "🎬 **Каталог**\n\n"
        "Выбери жанр, чтобы получить случайное фото/видео за монеты:\n"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👦 Мальчики (3 монеты)", callback_data="random_boys_photo")],
        [InlineKeyboardButton(text="👧 Девочки (3 монеты)", callback_data="random_girls_photo")],
        [InlineKeyboardButton(text="🎥 Видео (5 монет)", callback_data="random_video")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]
    ])
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")

# Выдача случайного контента (без повтора)
@dp.callback_query(F.data.startswith("random_"))
async def get_random_content(cb: types.CallbackQuery):
    data = cb.data.split("_")
    genre = data[1] # boys или girls
    mtype = data[2] # photo или video
    
    async with db_pool.acquire() as conn:
        # 1. Проверяем баланс
        user_bal = await conn.fetchval("SELECT balance FROM users WHERE tg_id=$1", cb.from_user.id)
        
        # Цена зависит от типа
        price = PRICE_PHOTO if mtype == "photo" else PRICE_VIDEO
        
        if user_bal < price:
            return await cb.answer(f"❌ Недостаточно монет! Нужно {price}, у тебя {user_bal}.", show_alert=True)
        
        # 2. Ищем случайное фото/видео, которое пользователь ещё не покупал
        media = await conn.fetchrow("""
            SELECT id, file_id, media_type FROM media 
            WHERE genre=$1 AND media_type=$2 AND status='approved' 
            AND id NOT IN (SELECT media_id FROM purchases WHERE user_id=$3)
            ORDER BY RANDOM() LIMIT 1
        """, genre, mtype, cb.from_user.id)
        
        if not media:
            return await cb.answer("😢 В этом жанре пока нет нового контента. Загляни позже!", show_alert=True)
        
        # 3. Списываем деньги и записываем покупку
        await conn.execute("UPDATE users SET balance=balance-$1 WHERE tg_id=$2", price, cb.from_user.id)
        await conn.execute("INSERT INTO purchases(user_id, media_id) VALUES($1, $2)", cb.from_user.id, media['id'])
        await conn.execute("UPDATE media SET views_count=views_count+1 WHERE id=$1", media['id'])
        
    # 4. Отправляем контент
    if media['media_type'] == "photo":
        await bot.send_photo(cb.from_user.id, media['file_id'], caption="🔥 Наслаждайся!")
    else:
        await bot.send_video(cb.from_user.id, media['file_id'], caption="🔥 Наслаждайся!")
    
    await cb.answer(f"✅ Снято {price} монет")

# --- МОДЕРАЦИЯ (ОДОБРЕНИЕ) ---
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

# --- МОДЕРАЦИЯ (ОТКЛОНЕНИЕ) ---
@dp.callback_query(F.data.startswith("reject:"))
async def reject(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID:
        return await cb.answer("Нет прав", show_alert=True)
    media_id = int(cb.data.split(":")[1])
    async with db_pool.acquire() as conn:
        await conn.execute("UPDATE media SET status='rejected' WHERE id=$1", media_id)
    await cb.message.edit_caption(caption=f"❌ Заявка #{media_id} отклонена")

async def main():
    await init_db()
    print("Бот с профилями и жанрами запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
