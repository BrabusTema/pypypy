import asyncio
import os
import asyncpg
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandObject
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

# ================= НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
MODERATOR_ID = int(os.getenv("MODERATOR_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")

REWARD_PHOTO = 1
REWARD_VIDEO = 2
PRICE_PHOTO = 1
PRICE_VIDEO = 2
REFERRAL_BONUS = 4
WELCOME_BONUS = 4  # Приветственные монеты
# =============================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
db_pool = None

# Состояния
class MediaForm(StatesGroup):
    waiting_for_genre = State()
    waiting_for_subcategory = State()
class SupportForm(StatesGroup):
    waiting_for_message = State()
class ReportForm(StatesGroup):
    waiting_for_reason = State()
class AdminReplyForm(StatesGroup):
    waiting_for_reply = State()
class BroadcastForm(StatesGroup):
    waiting_for_text = State()

async def init_db():
    global db_pool
    db_pool = await asyncpg.create_pool(DATABASE_URL, statement_cache_size=0)

# --- РЕГИСТРАЦИЯ С БОНУСОМ ---
async def get_user(tg_id, username, first_name, referrer_id=None):
    async with db_pool.acquire() as conn:
        user = await conn.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg_id)
        if not user:
            # Новый пользователь: даем бонус
            await conn.execute(
                "INSERT INTO users(tg_id, username, first_name, referrer_id, balance) VALUES($1, $2, $3, $4, $5)",
                tg_id, username, first_name, referrer_id, WELCOME_BONUS
            )
            # Бонус рефереру
            if referrer_id:
                await conn.execute("UPDATE users SET balance = balance + $1 WHERE tg_id = $2", REFERRAL_BONUS, referrer_id)
                try: await bot.send_message(referrer_id, f"🎉 По вашей ссылке зарегистрировался новый пользователь! Вам начислено {REFERRAL_BONUS} монеты.")
                except: pass
        else:
            await conn.execute("UPDATE users SET username=$1, first_name=$2 WHERE tg_id=$3", username, first_name, tg_id)
        return await conn.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg_id)

# --- КЛАВИАТУРЫ ---
def bottom_kb(is_admin=False):
    buttons = [
        [KeyboardButton(text="🏠 Главное меню")],
        [KeyboardButton(text="🆘 Поддержка"), KeyboardButton(text="👤 Профиль")]
    ]
    if is_admin:
        buttons.append([KeyboardButton(text="⚙️ Админ-панель"), KeyboardButton(text="📊 Статистика")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

def main_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="profile")],
        [InlineKeyboardButton(text="🎬 Смотреть каталог", callback_data="catalog")],
        [InlineKeyboardButton(text="📤 Загрузить контент", callback_data="upload")],
        [InlineKeyboardButton(text="🎁 Ежедневный бонус", callback_data="daily_bonus")],
        [InlineKeyboardButton(text="💰 Пополнить баланс (Stars)", callback_data="buy_coins")],
        [InlineKeyboardButton(text="💎 Прайс-лист", callback_data="prices")],
        [InlineKeyboardButton(text="📖 Как это работает", callback_data="guide")],
        [InlineKeyboardButton(text="🆘 Поддержка", callback_data="support")]
    ])

# --- СТАРТ ---
@dp.message(Command("start"))
async def start(message: types.Message, command: CommandObject):
    referrer_id = None
    if command.args and command.args.isdigit():
        referrer_id = int(command.args)
    
    await get_user(message.from_user.id, message.from_user.username, message.from_user.first_name, referrer_id)
    is_admin = (message.from_user.id == MODERATOR_ID)
    await message.answer(f"Привет, {message.from_user.first_name}! 👋\nДобро пожаловать на платформу.", reply_markup=bottom_kb(is_admin))
    await message.answer("Главное меню:", reply_markup=main_menu_kb())

@dp.message(F.text == "🏠 Главное меню")
async def main_menu_handler(message: types.Message):
    await message.answer("Главное меню:", reply_markup=main_menu_kb())

@dp.callback_query(F.data == "back_to_menu")
async def back_to_menu(cb: types.CallbackQuery):
    await cb.message.edit_text("Главное меню:", reply_markup=main_menu_kb())

# --- РУКОВОДСТВО ---
@dp.callback_query(F.data == "guide")
async def show_guide(cb: types.CallbackQuery):
    text = (
        "📖 **Как пользоваться ботом**\n\n"
        "📤 **Как заработать монеты?**\n"
        f"• Загрузи свое фото — получи **{REWARD_PHOTO}** монет (после проверки).\n"
        f"• Загрузи видео — получи **{REWARD_VIDEO}** монет (после проверки).\n"
        f"• Пригласи друга по своей ссылке — получи **{REFERRAL_BONUS}** монеты.\n\n"
        "🎬 **Что можно делать с монетами?**\n"
        f"• Смотреть фото других — **{PRICE_PHOTO}** монеты.\n"
        f"• Смотреть видео других — **{PRICE_VIDEO}** монет.\n\n"
        "📸 **Какой контент отправлять?**\n"
        "• Качественные фото и видео.\n"
        "• Фото\Видео себя или друзей.\n\n"
        "🆘 Если остались вопросы — пиши в Поддержку!"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]])
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")

# --- ПРАЙС-ЛИСТ ---
@dp.callback_query(F.data == "prices")
async def show_prices(cb: types.CallbackQuery):
    text = (
        "💎 **Прайс-лист**\n\n"
        "📤 **Заработать монеты (загрузка):**\n"
        f"🖼 Фото: +{REWARD_PHOTO} монет\n"
        f"🎬 Видео: +{REWARD_VIDEO} монет\n\n"
        "🎬 **Потратить монеты (просмотр):**\n"
        f"🖼 Фото: -{PRICE_PHOTO} монет\n"
        f"🎬 Видео: -{PRICE_VIDEO} монет\n\n"
        f"👥 **Реферальная система:**\n"
        f"За каждого приглашенного друга вы получаете +{REFERRAL_BONUS} монеты!\n"
        f"А новички получают **{WELCOME_BONUS}** монеты на старте!"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]])
    await cb.message.edit_text(text, reply_markup=kb, parse_mode="Markdown")

# --- ПРОФИЛЬ ---
@dp.callback_query(F.data == "profile")
async def show_profile(cb: types.CallbackQuery):
    await show_profile_logic(cb.from_user, cb.message)

@dp.message(F.text == "👤 Профиль")
async def profile_handler(message: types.Message):
    await show_profile_logic(message.from_user, message)

async def show_profile_logic(user, message):
    u = await get_user(user.id, user.username, user.first_name)
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start={user.id}"
    text = (
        f"👤 **Личный профиль**\n\n"
        f"🆔 Ваш ID: `{u['tg_id']}`\n"
        f"💰 Баланс: **{u['balance']} монет**\n"
        f"📅 Дата регистрации: {u['created_at'].strftime('%d.%m.%Y')}\n\n"
        f"🔗 **Ваша реферальная ссылка:**\n`{ref_link}`\n"
        f"*(Скопируйте и отправьте друзьям. За каждого нового пользователя вы получите +{REFERRAL_BONUS} монеты!)*"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]])
    await message.answer(text, reply_markup=kb, parse_mode="Markdown")

# --- ЗАГРУЗКА (С ПОДКАТЕГОРИЯМИ И АВТО-ОДОБРЕНИЕМ ДЛЯ АДМИНА) ---
@dp.callback_query(F.data == "upload")
async def start_upload(cb: types.CallbackQuery):
    await cb.message.answer("📤 Отправь мне фото или видео.")
    await cb.answer()

@dp.message(F.photo | F.video)
async def ask_genre(message: types.Message, state: FSMContext):
    if message.photo:
        file_id = message.photo[-1].file_id
        mtype = "photo"
    else:
        file_id = message.video.file_id
        mtype = "video"
    
    # Сохраняем в базу со статусом "ожидает жанра"
    async with db_pool.acquire() as conn:
        media_id = await conn.fetchval(
            "INSERT INTO media(author_id, file_id, media_type, status) VALUES($1, $2, $3, 'pending_genre') RETURNING id",
            message.from_user.id, file_id, mtype
        )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👦 Мальчики", callback_data=f"set_genre_boys_{media_id}")],
        [InlineKeyboardButton(text="👧 Девочки", callback_data=f"set_genre_girls_{media_id}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"cancel_upload_{media_id}")]
    ])
    await message.answer(f"Выбери жанр для этого {'фото' if mtype == 'photo' else 'видео'} (Заявка #{media_id}):", reply_markup=kb)

@dp.callback_query(F.data.startswith("set_genre_"))
async def process_genre(cb: types.CallbackQuery, state: FSMContext):
    parts = cb.data.split("_")
    genre = parts[2]
    media_id = int(parts[3])
    
    async with db_pool.acquire() as conn:
        # Получаем тип из базы
        row = await conn.fetchrow("SELECT media_type, file_id FROM media WHERE id=$1", media_id)
        if not row: 
            return await cb.answer("Заявка не найдена.")
        
        mtype = row['media_type']
        file_id = row['file_id']
        
        if mtype == "photo":
            status = 'approved' if cb.from_user.id == MODERATOR_ID else 'pending'
            await conn.execute("UPDATE media SET genre=$1, status=$2, price=$3 WHERE id=$4", genre, status, PRICE_PHOTO, media_id)
            
            if status == 'approved':
                await conn.execute("UPDATE users SET balance=balance+$1 WHERE tg_id=$2", REWARD_PHOTO, cb.from_user.id)
                await cb.message.edit_text(f"✅ Фото #{media_id} добавлено! Начислено {REWARD_PHOTO} монет.", reply_markup=None)
            else:
                # --- ОТПРАВКА ТЕБЕ НА МОДЕРАЦИЮ ---
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{media_id}"),
                    InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{media_id}")
                ]])
                genre_ru = "Мальчики" if genre == "boys" else "Девочки"
                caption = f"Заявка #{media_id}\nТип: Фото\nЖанр: {genre_ru}"
                
                await bot.send_photo(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)
                await cb.message.edit_text(f"📤 Фото #{media_id} отправлено на проверку!", reply_markup=None)
        else:
            # Для видео просто сохраняем жанр и ждем подкатегорию
            await conn.execute("UPDATE media SET genre=$1 WHERE id=$2", genre, media_id)
            subcats = ["Соло", "Минет", "Секс"] if genre == "girls" else ["Соло", "Минет", "Секс"]
            kb = [[InlineKeyboardButton(text=sub, callback_data=f"set_subcat_{media_id}_{sub}")] for sub in subcats]
            kb.append([InlineKeyboardButton(text="❌ Отмена", callback_data=f"cancel_upload_{media_id}")])
            await cb.message.edit_text(f"Выбери подкатегорию для видео #{media_id}:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

    await cb.answer()

@dp.callback_query(F.data.startswith("set_subcat_"))
async def process_subcategory(cb: types.CallbackQuery, state: FSMContext):
    parts = cb.data.split("_")
    media_id = int(parts[2])
    subcategory = "_".join(parts[3:])
    
    async with db_pool.acquire() as conn:
        status = 'approved' if cb.from_user.id == MODERATOR_ID else 'pending'
        # Получаем данные видео из базы
        row = await conn.fetchrow("SELECT file_id, media_type, genre FROM media WHERE id=$1", media_id)
        file_id, mtype, genre = row['file_id'], row['media_type'], row['genre']
        
        await conn.execute("UPDATE media SET subcategory=$1, status=$2, price=$3 WHERE id=$4", subcategory, status, PRICE_VIDEO, media_id)
        
        if status == 'approved':
            await conn.execute("UPDATE users SET balance=balance+$1 WHERE tg_id=$2", REWARD_VIDEO, cb.from_user.id)
            await cb.message.edit_text(f"✅ Видео #{media_id} добавлено! Начислено {REWARD_VIDEO} монет.", reply_markup=None)
        else:
            # --- ОТПРАВЛЯЕМ ТЕБЕ НА ПРОВЕРКУ ---
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{media_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{media_id}")
            ]])
            genre_ru = "Мальчики" if genre == "boys" else "Девочки"
            caption = f"Заявка #{media_id}\nОт: {cb.from_user.id}\nТип: {mtype}\nЖанр: {genre_ru}\nПодкат: {subcategory}"
            
            if mtype == "photo":
                await bot.send_photo(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)
            else:
                await bot.send_video(MODERATOR_ID, file_id, caption=caption, reply_markup=kb)
            # -------------------------------------
            await cb.message.edit_text(f"📤 Видео #{media_id} отправлено на проверку!", reply_markup=None)
    await cb.answer()


@dp.callback_query(F.data.startswith("cancel_upload_"))
async def cancel_upload(cb: types.CallbackQuery):
    media_id = int(cb.data.split("_")[2])
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM media WHERE id=$1 AND status='pending_genre'", media_id)
    await cb.message.edit_text("❌ Загрузка отменена.", reply_markup=None)
    await cb.answer()

# --- КАТАЛОГ (С ПОДКАТЕГОРИЯМИ) ---
@dp.callback_query(F.data == "catalog")
async def catalog_menu(cb: types.CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🖼 Фото", callback_data="cat_photo")],
        [InlineKeyboardButton(text="🎥 Видео", callback_data="cat_video")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]
    ])
    await cb.message.edit_text("🎬 Что ты хочешь посмотреть?", reply_markup=kb)

@dp.callback_query(F.data.startswith("cat_"))
async def choose_genre(cb: types.CallbackQuery):
    mtype = cb.data.split("_")[1]
    
    if mtype == "photo":
        # Для фото сразу жанры
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="👦 Мальчики", callback_data=f"random_photo_boys_photo")],
            [InlineKeyboardButton(text="👧 Девочки", callback_data=f"random_photo_girls_photo")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="catalog")]
        ])
        await cb.message.edit_text("Выбери жанр фото:", reply_markup=kb)
    else:
        # Для видео сначала жанр
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="👦 Мальчики", callback_data=f"catgen_video_boys")],
            [InlineKeyboardButton(text="👧 Девочки", callback_data=f"catgen_video_girls")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="catalog")]
        ])
        await cb.message.edit_text("Выбери жанр видео:", reply_markup=kb)

@dp.callback_query(F.data.startswith("catgen_"))
async def choose_subcategory(cb: types.CallbackQuery):
    parts = cb.data.split("_")
    mtype, genre = parts[1], parts[2]
    
    if genre == "boys":
        subcats = ["Соло", "Минет", "Секс"] # Твои названия
    else:
        subcats = ["Соло", "Минет", "Секс"] # Твои названия
    
    kb = []
    for sub in subcats:
        kb.append([InlineKeyboardButton(text=sub, callback_data=f"random_video_{genre}_{sub}")])
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="catalog")])
    
    await cb.message.edit_text(f"Выбери подкатегорию:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))



@dp.callback_query(F.data.startswith("random_"))
async def get_random_content(cb: types.CallbackQuery):
    parts = cb.data.split("_")
    mtype = parts[1]
    
    if mtype == "photo":
        genre = parts[2]
        subcategory = None # Для фото подкатегория не нужна
    else:
        genre = parts[2]
        subcategory = parts[3]
    
    async with db_pool.acquire() as conn:
        await conn.execute("INSERT INTO genre_clicks(user_id, genre, media_type) VALUES($1, $2, $3)", cb.from_user.id, genre, mtype)
        
        user_bal = await conn.fetchval("SELECT balance FROM users WHERE tg_id=$1", cb.from_user.id)
        price = PRICE_PHOTO if mtype == "photo" else PRICE_VIDEO
        if user_bal < price:
            return await cb.answer(f"❌ Недостаточно монет! Нужно {price}, у тебя {user_bal}.", show_alert=True)
        
        # Если фото - ищем без подкатегории, если видео - с подкатегорией
                # Для фото (добавили author_id != cb.from_user.id)
        if mtype == "photo":
            media = await conn.fetchrow("""
                SELECT id, file_id, media_type FROM media 
                WHERE genre=$1 AND media_type='photo' AND status='approved' 
                AND author_id != $2
                AND id NOT IN (SELECT media_id FROM purchases WHERE user_id=$2) 
                ORDER BY RANDOM() LIMIT 1
            """, genre, cb.from_user.id)
        # Для видео (добавили author_id != cb.from_user.id)
        else:
            media = await conn.fetchrow("""
                SELECT id, file_id, media_type FROM media 
                WHERE genre=$1 AND subcategory=$2 AND media_type='video' AND status='approved' 
                AND author_id != $3
                AND id NOT IN (SELECT media_id FROM purchases WHERE user_id=$3) 
                ORDER BY RANDOM() LIMIT 1
            """, genre, subcategory, cb.from_user.id)
        
        if not media:
             await cb.answer("😢 Нет контента.", show_alert=True)
             return await cb.message.answer("😢 В этой категории пока нет нового контента. Загляни позже!")
        
        await conn.execute("UPDATE users SET balance=balance-$1 WHERE tg_id=$2", price, cb.from_user.id)
        await conn.execute("INSERT INTO purchases(user_id, media_id) VALUES($1, $2)", cb.from_user.id, media['id'])
    
    report_kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🚩 Пожаловаться", callback_data=f"report:{media['id']}")
    ]])
    
    if media['media_type'] == "photo":
        await bot.send_photo(cb.from_user.id, media['file_id'], caption="🔥", reply_markup=report_kb)
    else:
        await bot.send_video(cb.from_user.id, media['file_id'], caption="🔥", reply_markup=report_kb)
    await cb.answer(f"✅ Снято {price} монет")



# --- ЖАЛОБЫ ---
@dp.callback_query(F.data.startswith("report:"))
async def report_start(cb: types.CallbackQuery, state: FSMContext):
    media_id = int(cb.data.split(":")[1])
    await state.update_data(report_media_id=media_id)
    await cb.message.answer("✍️ Напиши причину жалобы:")
    await state.set_state(ReportForm.waiting_for_reason)
    await cb.answer()

@dp.message(ReportForm.waiting_for_reason)
async def report_send(message: types.Message, state: FSMContext):
    data = await state.get_data()
    media_id = data['report_media_id']
    async with db_pool.acquire() as conn:
        report_id = await conn.fetchval(
            "INSERT INTO reports(media_id, reporter_id, reason) VALUES($1, $2, $3) RETURNING id",
            media_id, message.from_user.id, message.text
        )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✍️ Ответить анонимно", callback_data=f"admin_reply:{report_id}:{message.from_user.id}")
    ]])
    admin_text = f"🚩 **Новая жалоба #{report_id}**\nНа контент: #{media_id}\nОт: {message.from_user.id}\nПричина: {message.text}"
    await bot.send_message(MODERATOR_ID, admin_text, reply_markup=kb, parse_mode="Markdown")
    await message.answer("✅ Жалоба отправлена.")
    await state.clear()

# --- ПОДДЕРЖКА ---
@dp.message(F.text == "🆘 Поддержка")
async def support_start_msg(message: types.Message, state: FSMContext):
    await message.answer("✍️ Напиши свой вопрос или проблему одним сообщением.")
    await state.set_state(SupportForm.waiting_for_message)

@dp.callback_query(F.data == "support")
async def support_start_cb(cb: types.CallbackQuery, state: FSMContext):
    await cb.message.answer("✍️ Напиши свой вопрос или проблему одним сообщением.")
    await state.set_state(SupportForm.waiting_for_message)
    await cb.answer()

@dp.message(SupportForm.waiting_for_message)
async def support_send(message: types.Message, state: FSMContext):
    async with db_pool.acquire() as conn:
        ticket_id = await conn.fetchval("INSERT INTO support_tickets(user_id, message) VALUES($1, $2) RETURNING id", message.from_user.id, message.text)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✍️ Ответить анонимно", callback_data=f"support_reply:{ticket_id}:{message.from_user.id}")
    ]])
    admin_text = f"🆘 **Новое сообщение в поддержку** (Тикет #{ticket_id})\nОт: {message.from_user.id}\n\nТекст: {message.text}"
    await bot.send_message(MODERATOR_ID, admin_text, reply_markup=kb, parse_mode="Markdown")
    await message.answer("✅ Твой вопрос отправлен администратору.")
    await state.clear()

# --- ОТВЕТ НА ЖАЛОБУ/ПОДДЕРЖКУ (АНОНИМНО) ---
@dp.callback_query(F.data.startswith("admin_reply:") | F.data.startswith("support_reply:"))
async def admin_reply_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != MODERATOR_ID: return
    parts = cb.data.split(":")
    prefix, obj_id, user_id = parts[0], int(parts[1]), int(parts[2])
    await state.update_data(prefix=prefix, obj_id=obj_id, target_user=user_id)
    await cb.message.answer(f"✍️ Напиши ответ пользователю {user_id}:")
    await state.set_state(AdminReplyForm.waiting_for_reply)
    await cb.answer()

@dp.message(AdminReplyForm.waiting_for_reply)
async def admin_reply_send(message: types.Message, state: FSMContext):
    data = await state.get_data()
    target_user, prefix, obj_id = data['target_user'], data['prefix'], data['obj_id']
    try:
        await bot.send_message(target_user, f"📩 **Ответ администрации:**\n\n{message.text}", parse_mode="Markdown")
        await message.answer("✅ Ответ отправлен анонимно!")
        async with db_pool.acquire() as conn:
            if prefix == "admin_reply":
                await conn.execute("UPDATE reports SET admin_reply=$1, status='closed' WHERE id=$2", message.text, obj_id)
            else:
                await conn.execute("UPDATE support_tickets SET status='closed' WHERE id=$1", obj_id)
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")
    await state.clear()

# --- МОДЕРАЦИЯ ---
@dp.callback_query(F.data.startswith("approve:"))
async def approve(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    media_id = int(cb.data.split(":")[1])
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("SELECT author_id, media_type FROM media WHERE id=$1", media_id)
        author_id, mtype = row['author_id'], row['media_type']
        price = PRICE_PHOTO if mtype == "photo" else PRICE_VIDEO
        reward = REWARD_PHOTO if mtype == "photo" else REWARD_VIDEO
        await conn.execute("UPDATE media SET status='approved', price=$1 WHERE id=$2", price, media_id)
        await conn.execute("UPDATE users SET balance=balance+$1 WHERE tg_id=$2", reward, author_id)
    await cb.message.edit_caption(caption=f"✅ Заявка #{media_id} одобрена")
    try: await bot.send_message(author_id, f"✅ Контент одобрен! +{reward} монет.")
    except: pass

@dp.callback_query(F.data.startswith("reject:"))
async def reject(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    media_id = int(cb.data.split(":")[1])
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("SELECT author_id FROM media WHERE id=$1", media_id)
        if row:
            author_id = row['author_id']
            await conn.execute("UPDATE media SET status='rejected' WHERE id=$1", media_id)
            try: await bot.send_message(author_id, "❌ Ваша заявка отклонена модератором. Попробуйте другое фото/видео.")
            except: pass
    await cb.message.edit_caption(caption=f"❌ Заявка #{media_id} отклонена (автор уведомлен)")

# --- АДМИН-ПАНЕЛЬ ---
# --- АДМИН-ПАНЕЛЬ ---
@dp.message(F.text == "⚙️ Админ-панель")
async def admin_panel(message: types.Message):
    if message.from_user.id != MODERATOR_ID: return
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🖼 Посмотреть и удалить", callback_data="admin_view")],
        [InlineKeyboardButton(text="📥 Выгрузить новые фото", callback_data="admin_export")],
        [InlineKeyboardButton(text="⏳ Старые заявки", callback_data="admin_pending")],
        [InlineKeyboardButton(text="🔄 Сбросить историю выгрузки", callback_data="admin_reset_export")],
        [InlineKeyboardButton(text="📢 Сделать рассылку", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="🏆 Топ рефералов", callback_data="admin_refs")]
    ])
    await message.answer("⚙️ **Админ-панель**\nЧто будем делать?", reply_markup=kb, parse_mode="Markdown")

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != MODERATOR_ID: return
    await cb.message.answer("✍️ Отправь текст, который хочешь разослать всем пользователям:")
    await state.set_state(BroadcastForm.waiting_for_text)
    await cb.answer()


@dp.message(BroadcastForm.waiting_for_text)
async def broadcast_send(message: types.Message, state: FSMContext):
    if message.from_user.id != MODERATOR_ID: return
    
    # Защита от случайного запуска, если написал не текст, а картинку
    text_to_send = message.text if message.text else "⚠️ (Админ отправил не текст, а файл. Файлы в рассылке не поддерживаются.)"
    
    # Получаем всех пользователей из базы
    async with db_pool.acquire() as conn:
        users = await conn.fetch("SELECT tg_id FROM users")
    
    await message.answer(f"🚀 Начинаю рассылку для {len(users)} пользователей...")
    
    success = 0
    for u in users:
        try:
            await bot.send_message(u['tg_id'], text_to_send)
            success += 1
            # Пауза 0.05 сек, чтобы Telegram не забанил бота за спам
            await asyncio.sleep(0.05) 
        except Exception:
            # Пропускаем тех, кто заблокировал бота
            pass
            
    await message.answer(f"✅ Рассылка завершена!\nОтправлено: {success} из {len(users)} пользователей.")
    await state.clear() # Сбрасываем состояние

@dp.callback_query(F.data == "admin_refs")
async def admin_refs_cb(cb: types.CallbackQuery):
    await show_refs(cb.message)
    await cb.answer()


@dp.callback_query(F.data == "admin_view")
async def admin_view_cb(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    await cb.message.delete()
    await show_admin_page(cb.from_user.id, page=0)
    await cb.answer()

@dp.callback_query(F.data == "admin_export")
async def admin_export(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    
    async with db_pool.acquire() as conn:
        last_id_str = await conn.fetchval("SELECT value FROM bot_settings WHERE key='last_export_id'")
        last_id = int(last_id_str) if last_id_str else 0
        items = await conn.fetch("SELECT id, file_id, media_type FROM media WHERE status='approved' AND id > $1 ORDER BY id ASC", last_id)
    
    if not items:
        return await cb.message.answer("📭 Новых файлов нет. Все уже выгружено!")
    
    await cb.message.answer(f"📥 Начинаю выгрузку {len(items)} новых файлов...")
    max_id = last_id
    
    for item in items:
        try:
            caption = f"📦 Экспорт #{item['id']}"
            if item['media_type'] == 'photo':
                await bot.send_photo(cb.from_user.id, item['file_id'], caption=caption)
            else:
                await bot.send_video(cb.from_user.id, item['file_id'], caption=caption)
            max_id = max(max_id, item['id'])
            await asyncio.sleep(0.5) 
        except Exception as e:
            await cb.message.answer(f"❌ Ошибка #{item['id']}: {e}")
    
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO bot_settings(key, value) VALUES('last_export_id', $1) ON CONFLICT (key) DO UPDATE SET value=$1",
            str(max_id)
        )
    await cb.message.answer(f"✅ Выгрузка завершена! Последний ID: {max_id}")
    await cb.answer()

@dp.callback_query(F.data == "admin_reset_export")
async def admin_reset_export(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM bot_settings WHERE key='last_export_id'")
    await cb.message.answer("🔄 История выгрузки сброшена. Следующая выгрузка начнется с самого первого файла.")
    await cb.answer()



async def show_admin_page(chat_id, page):
    limit = 5
    offset = page * limit
    async with db_pool.acquire() as conn:
        total = await conn.fetchval("SELECT COUNT(*) FROM media WHERE status='approved'")
        items = await conn.fetch("SELECT id, media_type, genre, file_id FROM media WHERE status='approved' ORDER BY id DESC LIMIT $1 OFFSET $2", limit, offset)
    if not items and page > 0: return
    nav_buttons = []
    if page > 0: nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"admin_page:{page-1}"))
    if offset + limit < total: nav_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"admin_page:{page+1}"))
    if nav_buttons:
        await bot.send_message(chat_id, f"Страница {page+1} из {(total+limit-1)//limit}", reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav_buttons]))
    for item in items:
        genre_ru = "Мальчики" if item['genre'] == 'boys' else "Девочки"
        caption = f"🆔 ID: {item['id']}\nТип: {item['media_type']}\nЖанр: {genre_ru}"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🗑 Удалить", callback_data=f"admin_delete:{item['id']}")]])
        if item['media_type'] == 'photo':
            await bot.send_photo(chat_id, item['file_id'], caption=caption, reply_markup=kb)
        else:
            await bot.send_video(chat_id, item['file_id'], caption=caption, reply_markup=kb)

@dp.callback_query(F.data.startswith("admin_page:"))
async def admin_page_cb(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    page = int(cb.data.split(":")[1])
    await cb.message.delete()
    await show_admin_page(cb.from_user.id, page)
    await cb.answer()

@dp.callback_query(F.data.startswith("admin_delete:"))
async def admin_delete(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    media_id = int(cb.data.split(":")[1])
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM media WHERE id=$1", media_id)
        await conn.execute("DELETE FROM purchases WHERE media_id=$1", media_id)
    await cb.message.edit_caption(caption=f"❌ Контент #{media_id} БЫЛ УДАЛЕН.", reply_markup=None)
    await cb.answer("Удалено!")

# --- СТАТИСТИКА И СПИСОК ПОЛЬЗОВАТЕЛЕЙ ---
@dp.message(Command("stats"))
@dp.message(F.text == "📊 Статистика")
async def show_stats(message: types.Message):
    if message.from_user.id != MODERATOR_ID:
        return await message.answer("У вас нет прав.")
    await show_stats_page(message.from_user.id, page=0)

async def show_stats_page(chat_id, page):
    limit = 10
    offset = page * limit
    
    async with db_pool.acquire() as conn:
        # Общая сводка
        total_users = await conn.fetchval("SELECT COUNT(*) FROM users")
        total_media = await conn.fetchval("SELECT COUNT(*) FROM media WHERE status='approved'")
        pending_media = await conn.fetchval("SELECT COUNT(*) FROM media WHERE status='pending'")
        total_reports = await conn.fetchval("SELECT COUNT(*) FROM reports")
        
        # --- НОВОЕ: СЧЕТЧИК КОНТЕНТА ПО ЖАНРАМ ---
        # Считаем фото
        photo_boys = await conn.fetchval("SELECT COUNT(*) FROM media WHERE media_type='photo' AND genre='boys' AND status='approved'")
        photo_girls = await conn.fetchval("SELECT COUNT(*) FROM media WHERE media_type='photo' AND genre='girls' AND status='approved'")
        # Считаем видео
        video_boys = await conn.fetchval("SELECT COUNT(*) FROM media WHERE media_type='video' AND genre='boys' AND status='approved'")
        video_girls = await conn.fetchval("SELECT COUNT(*) FROM media WHERE media_type='video' AND genre='girls' AND status='approved'")
        # -----------------------------------------

        # Список пользователей для текущей страницы
        users = await conn.fetch("SELECT tg_id, username, first_name, balance, created_at FROM users ORDER BY created_at DESC LIMIT $1 OFFSET $2", limit, offset)
    
    # Формируем текст статистики
    if page == 0:
        summary = (
            f"📊 **Общая статистика**\n"
            f"👥 Всего пользователей: **{total_users}**\n"
            f"🖼 Одобрено контента: **{total_media}**\n"
            f"⏳ На модерации: **{pending_media}**\n"
            f"🚩 Жалоб: **{total_reports}**\n\n"
            
            f"📈 **Счетчик контента:**\n"
            f"🖼 Фото (Мальчики): **{photo_boys}**\n"
            f"🖼 Фото (Девочки): **{photo_girls}**\n"
            f"🎬 Видео (Мальчики): **{video_boys}**\n"
            f"🎬 Видео (Девочки): **{video_girls}**\n\n"
            
            "👤 **Последние зарегистрированные:**"
        )
        await bot.send_message(chat_id, summary, parse_mode="Markdown")
    
    
    
    # Формируем список пользователей
    text = ""
    for u in users:
        username = f"@{u['username']}" if u['username'] else "Нет username"
        text += f"🆔 `{u['tg_id']}` | {username} | {u['first_name']} | 💰 {u['balance']} | 📅 {u['created_at'].strftime('%d.%m.%Y')}\n"
    
    if not text:
        text = "Пользователей на этой странице нет."
    
    # Кнопки навигации
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"stats_page:{page-1}"))
    if offset + limit < total_users:
        nav_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"stats_page:{page+1}"))
    
    kb = InlineKeyboardMarkup(inline_keyboard=[nav_buttons]) if nav_buttons else None
    
    await bot.send_message(chat_id, text, reply_markup=kb, parse_mode="Markdown")

# Обработка листания страниц статистики
@dp.callback_query(F.data.startswith("stats_page:"))
async def stats_page_cb(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    page = int(cb.data.split(":")[1])
    await cb.message.delete()
    await show_stats_page(cb.from_user.id, page)
    await cb.answer()
# --- РАССЫЛКА ---
@dp.message(Command("broadcast"))
async def broadcast_start(message: types.Message, state: FSMContext):
    if message.from_user.id != MODERATOR_ID: return
    await message.answer("✍️ Напиши сообщение, которое хочешь разослать всем пользователям:")
    await state.set_state(AdminReplyForm.waiting_for_reply) # Используем это состояние
    await state.update_data(is_broadcast=True)

# Ловим текст рассылки (встраиваем в существующий обработчик admin_reply_send)
@dp.message(AdminReplyForm.waiting_for_reply)
async def admin_reply_send(message: types.Message, state: FSMContext):
    data = await state.get_data()
    
    # Проверяем, это рассылка или ответ?
    if data.get('is_broadcast'):
        async with db_pool.acquire() as conn:
            users = await conn.fetch("SELECT tg_id FROM users")
        
        success = 0
        for u in users:
            try:
                await bot.send_message(u['tg_id'], message.text)
                success += 1
                await asyncio.sleep(0.05) # Защита от бана
            except: pass
        
        await message.answer(f"✅ Рассылка завершена! Отправлено {success} из {len(users)} пользователям.")
        await state.clear()
        return
    
    # ... (дальше идет старый код ответа на жалобы/поддержку, он должен остаться) ...

@dp.message(Command("refs"))
async def show_refs(message: types.Message):
    if message.from_user.id != MODERATOR_ID: return
    
    async with db_pool.acquire() as conn:
        # Ищем, у кого есть рефералы, и считаем их
        refs = await conn.fetch("""
            SELECT u.tg_id, u.username, u.first_name, COUNT(r.tg_id) as invited_count
            FROM users u
            JOIN users r ON r.referrer_id = u.tg_id
            GROUP BY u.tg_id, u.username, u.first_name
            ORDER BY invited_count DESC
            LIMIT 20
        """)
    
    if not refs:
        return await message.answer("Пока никто никого не приглашал.")
    
    text = "🏆 **Топ приглашающих:**\n\n"
    for i, r in enumerate(refs, 1):
        username = f"@{r['username']}" if r['username'] else r['first_name']
        text += f"{i}. {username} (`{r['tg_id']}`) — **{r['invited_count']}** чел.\n"
    
    await message.answer(text, parse_mode="Markdown")


@dp.callback_query(F.data == "admin_pending")
async def admin_pending(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    
    await cb.answer("Загружаю...")
    
    async with db_pool.acquire() as conn:
        # Добавляем subcategory в запрос к базе
        items = await conn.fetch("SELECT id, file_id, media_type, genre, subcategory FROM media WHERE status='pending' ORDER BY id ASC")
    
    if not items:
        return await cb.message.answer("Все заявки уже проверены! 🎉")
    
    await cb.message.answer(f"Найдено {len(items)} старых заявок. Отправляю...")
    
    for item in items:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Одобрить", callback_data=f"approve:{item['id']}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject:{item['id']}")
        ]])
        
        genre_ru = "Мальчики" if item['genre'] == 'boys' else "Девочки" if item['genre'] == 'girls' else "Не выбран"
        
        # Проверяем, есть ли подкатегория
        subcat = item['subcategory'] if item['subcategory'] else "Не указана"
        
        # Если это фото, подкатегория не нужна
        if item['media_type'] == 'photo':
            caption = f"Старая заявка #{item['id']}\nТип: Фото\nЖанр: {genre_ru}"
        else:
            caption = f"Старая заявка #{item['id']}\nТип: Видео\nЖанр: {genre_ru}\nПодкатегория: {subcat}"
        
        try:
            if item['media_type'] == 'photo':
                await bot.send_photo(MODERATOR_ID, item['file_id'], caption=caption, reply_markup=kb)
            else:
                await bot.send_video(MODERATOR_ID, item['file_id'], caption=caption, reply_markup=kb)
            await asyncio.sleep(0.5)
        except Exception as e:
            await cb.message.answer(f"Ошибка с заявкой #{item['id']}: {e}")

# --- ЕЖЕДНЕВНЫЙ БОНУС ---
@dp.callback_query(F.data == "daily_bonus")
async def daily_bonus(cb: types.CallbackQuery):
    async with db_pool.acquire() as conn:
        user = await conn.fetchrow("SELECT last_bonus_date FROM users WHERE tg_id=$1", cb.from_user.id)
        
        # Получаем текущую дату (без времени)
        today = asyncio.get_running_loop().time() # Заглушка, используем SQL
        # Проверяем, получал ли он бонус сегодня
        has_received = await conn.fetchval("SELECT last_bonus_date = CURRENT_DATE FROM users WHERE tg_id=$1", cb.from_user.id)
        
        if has_received:
            return await cb.answer("❌ Вы уже получали бонус сегодня! Приходите завтра.", show_alert=True)
        
        # Начисляем 2 монеты (можешь поменять цифру)
        BONUS_AMOUNT = 2
        await conn.execute("UPDATE users SET balance = balance + $1, last_bonus_date = CURRENT_DATE WHERE tg_id=$2", BONUS_AMOUNT, cb.from_user.id)
        
    await cb.answer(f"🎁 Вы получили {BONUS_AMOUNT} монеты! Приходите завтра.", show_alert=True)
    # Обновляем сообщение, чтобы убрать кнопку (опционально)
    try:
        await cb.message.edit_reply_markup(reply_markup=main_menu_kb())
    except:
        pass



# --- ПОКУПКА ЗВЕЗД (ПОПОЛНЕНИЕ) ---
from aiogram.types import LabeledPrice, PreCheckoutQuery

# --- ПОКУПКА ЗВЕЗД (ПОПОЛНЕНИЕ) ---
@dp.callback_query(F.data == "buy_coins")
async def buy_coins(cb: types.CallbackQuery):
    # ВАЖНО: Меняй цены только здесь!
    # Формат: (звезды, монеты)
    packs = [
        (10, 20),   # 10 звезд = 10 монет
        (50, 120),   # 50 звезд = 60 монет (бонус)
        (100, 280)  # 100 звезд = 150 монет (максимальный бонус)
    ]
    
    kb = []
    for stars, coins in packs:
        kb.append([InlineKeyboardButton(text=f"⭐ {stars} звёзд = 💰 {coins} монет", callback_data=f"pay_{stars}_{coins}")])
    kb.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")])
    
    await cb.message.edit_text("💰 **Выбери пакет монет:**\n\nЧем больше пакет, тем выгоднее курс!", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb), parse_mode="Markdown")

# --- ОТПРАВКА СЧЕТА ---
@dp.callback_query(F.data.startswith("pay_"))
async def send_invoice(cb: types.CallbackQuery):
    parts = cb.data.split("_")
    stars = int(parts[1])
    coins = int(parts[2])
    
    await cb.message.answer_invoice(
        title=f"Покупка {coins} монет",
        description=f"Вы получите {coins} монет на свой баланс.",
        payload=f"buy_{coins}_coins",
        provider_token="", # Для звёзд оставляем пустым!
        currency="XTR", # Код Telegram Stars
        prices=[LabeledPrice(label=f"{coins} монет", amount=stars)],
    )
    await cb.answer()

# --- ПРОВЕРКА ПЕРЕД ОПЛАТОЙ (ОБЯЗАТЕЛЬНО) ---
@dp.pre_checkout_query()
async def pre_checkout(pre_checkout_q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_q.id, ok=True)

# --- УСПЕШНАЯ ОПЛАТА ---
@dp.message(F.successful_payment)
async def successful_payment(message: types.Message):
    payload = message.successful_payment.invoice_payload # "buy_10_coins"
    coins = int(payload.split("_")[1])
    stars = message.successful_payment.total_amount
    
    async with db_pool.acquire() as conn:
        await conn.execute("UPDATE users SET balance = balance + $1 WHERE tg_id=$2", coins, message.from_user.id)
        await conn.execute("INSERT INTO payments(user_id, amount_stars, amount_coins) VALUES($1, $2, $3)", message.from_user.id, stars, coins)
    
    await message.answer(f"✅ **Оплата прошла успешно!**\nВам начислено {coins} монет. Спасибо за поддержку! 💎", parse_mode="Markdown")

async def main():
    await init_db()
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
