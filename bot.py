import asyncio
import os
import asyncpg
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

# ================= НАСТРОЙКИ =================
BOT_TOKEN = os.getenv("BOT_TOKEN")
MODERATOR_ID = int(os.getenv("MODERATOR_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")

REWARD_PHOTO = 1
REWARD_VIDEO = 2
PRICE_PHOTO = 2
PRICE_VIDEO = 4
# =============================================

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
db_pool = None

# Состояния
class MediaForm(StatesGroup):
    waiting_for_genre = State()

class SupportForm(StatesGroup):
    waiting_for_message = State()

class ReportForm(StatesGroup):
    waiting_for_reason = State()

class AdminReplyForm(StatesGroup):
    waiting_for_reply = State()

async def init_db():
    global db_pool
    db_pool = await asyncpg.create_pool(DATABASE_URL)

async def get_user(tg_id, username, first_name):
    async with db_pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO users(tg_id, username, first_name) VALUES($1, $2, $3) ON CONFLICT (tg_id) DO UPDATE SET username=$2, first_name=$3",
            tg_id, username, first_name
        )
        return await conn.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg_id)

# --- ПОСТОЯННАЯ КЛАВИАТУРА (ВНИЗУ ЭКРАНА) ---
def bottom_kb(is_admin=False):
    buttons = [
        [KeyboardButton(text="🏠 Главное меню")],
        [KeyboardButton(text="🆘 Поддержка"), KeyboardButton(text="👤 Профиль")]
    ]
    if is_admin:
        buttons.append([KeyboardButton(text="⚙️ Админ-панель")])
    return ReplyKeyboardMarkup(keyboard=buttons, resize_keyboard=True)

# --- ИНЛАЙН МЕНЮ ---
def main_menu_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Мой профиль", callback_data="profile")],
        [InlineKeyboardButton(text="🎬 Смотреть каталог", callback_data="catalog")],
        [InlineKeyboardButton(text="📤 Загрузить контент", callback_data="upload")],
        [InlineKeyboardButton(text="🆘 Поддержка", callback_data="support")]
    ])

@dp.message(Command("start"))
async def start(message: types.Message):
    await get_user(message.from_user.id, message.from_user.username, message.from_user.first_name)
    is_admin = (message.from_user.id == MODERATOR_ID)
    await message.answer(
        f"Привет, {message.from_user.first_name}! 👋\n"
        "Добро пожаловать на платформу.\n\n"
        "Выбери действие на клавиатуре ниже:",
        reply_markup=bottom_kb(is_admin),
    )
    await message.answer("Главное меню:", reply_markup=main_menu_kb())

@dp.message(F.text == "🏠 Главное меню")
async def main_menu_handler(message: types.Message):
    await message.answer("Главное меню:", reply_markup=main_menu_kb())

@dp.message(F.text == "👤 Профиль")
async def profile_handler(message: types.Message):
    await show_profile_logic(message.from_user, message)

@dp.callback_query(F.data == "profile")
async def show_profile(cb: types.CallbackQuery):
    await show_profile_logic(cb.from_user, cb.message)

async def show_profile_logic(user, message):
    u = await get_user(user.id, user.username, user.first_name)
    async with db_pool.acquire() as conn:
        approved_count = await conn.fetchval("SELECT COUNT(*) FROM media WHERE author_id=$1 AND status='approved'", user.id)
    
    text = (
        f"👤 **Личный профиль**\n\n"
        f"🆔 Ваш ID: `{u['tg_id']}`\n"
        f"💰 Баланс: **{u['balance']} монет**\n"
        f"📅 Дата регистрации: {u['created_at'].strftime('%d.%m.%Y')}\n"
        f"📸 Загружено контента: **{approved_count}** шт.\n\n"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="back_to_menu")]])
    await message.answer(text, reply_markup=kb, parse_mode="Markdown")

@dp.callback_query(F.data == "back_to_menu")
async def back_to_menu(cb: types.CallbackQuery):
    await cb.message.edit_text("Главное меню:", reply_markup=main_menu_kb())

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
        ticket_id = await conn.fetchval(
            "INSERT INTO support_tickets(user_id, message) VALUES($1, $2) RETURNING id",
            message.from_user.id, message.text
        )
    
    # Создаем кнопку для анонимного ответа
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✍️ Ответить анонимно", callback_data=f"support_reply:{ticket_id}:{message.from_user.id}")
    ]])
    
    admin_text = (
        f"🆘 **Новое сообщение в поддержку** (Тикет #{ticket_id})\n"
        f"От: {message.from_user.id} (@{message.from_user.username})\n\n"
        f"Текст: {message.text}"
    )
    
    # Отправляем тебе с кнопкой
    await bot.send_message(MODERATOR_ID, admin_text, reply_markup=kb, parse_mode="Markdown")
    
    await message.answer("✅ Твой вопрос отправлен администратору. Ожидай ответа!")
    await state.clear()

# --- ОТВЕТ НА ТИКЕТ ПОДДЕРЖКИ (АНОНИМНО) ---
@dp.callback_query(F.data.startswith("support_reply:"))
async def support_reply_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != MODERATOR_ID: return
    
    parts = cb.data.split(":")
    ticket_id = int(parts[1])
    user_id = int(parts[2])
    
    await state.update_data(ticket_id=ticket_id, target_user=user_id)
    await cb.message.answer(f"✍️ Напиши ответ пользователю {user_id} (он придет от имени Администрации):")
    await state.set_state(AdminReplyForm.waiting_for_reply)
    await cb.answer()

# Ловим текст ответа от админа
@dp.message(AdminReplyForm.waiting_for_reply)
async def admin_reply_send(message: types.Message, state: FSMContext):
    data = await state.get_data()
    target_user = data['target_user']
    
    # Проверяем, откуда пришел ответ (из поддержки или из жалобы)
    ticket_id = data.get('ticket_id')
    report_id = data.get('report_id')
    
    try:
        await bot.send_message(target_user, f"📩 **Ответ администрации:**\n\n{message.text}", parse_mode="Markdown")
        await message.answer("✅ Ответ отправлен анонимно!")
        
        # Если это был тикет поддержки, можно обновить его статус в базе (если поле есть)
        if ticket_id:
            async with db_pool.acquire() as conn:
                await conn.execute("UPDATE support_tickets SET status='closed' WHERE id=$1", ticket_id)
                
        # Если это была жалоба — обновляем её
        elif report_id:
            async with db_pool.acquire() as conn:
                await conn.execute("UPDATE reports SET admin_reply=$1, status='closed' WHERE id=$2", message.text, report_id)
                
    except Exception as e:
        await message.answer(f"❌ Ошибка: не удалось отправить. {e}")
    
    await state.clear()

@dp.message(F.reply_to_message)
async def reply_to_user(message: types.Message):
    if message.from_user.id != MODERATOR_ID: return
    if "Новое сообщение в поддержку" in message.reply_to_message.text:
        try:
            user_id = int(message.reply_to_message.text.split("От: ")[1].split(" ")[0])
            await bot.send_message(user_id, f"📩 **Ответ от поддержки:**\n\n{message.text}", parse_mode="Markdown")
            await message.answer("✅ Ответ отправлен!")
        except Exception as e:
            await message.answer(f"❌ Ошибка: {e}")

# --- ЗАГРУЗКА КОНТЕНТА ---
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
    
    await state.update_data(file_id=file_id, media_type=mtype)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👦 Мальчики", callback_data="set_genre_boys")],
        [InlineKeyboardButton(text="👧 Девочки", callback_data="set_genre_girls")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="back_to_menu")]
    ])
    await message.answer("Выбери жанр:", reply_markup=kb)
    await state.set_state(MediaForm.waiting_for_genre)

@dp.callback_query(MediaForm.waiting_for_genre, F.data.startswith("set_genre_"))
async def process_genre(cb: types.CallbackQuery, state: FSMContext):
    genre = cb.data.split("_")[2]
    data = await state.get_data()
    file_id = data['file_id']
    mtype = data['media_type']
    
    async with db_pool.acquire() as conn:
        media_id = await conn.fetchval(
            "INSERT INTO media(author_id, file_id, media_type, genre) VALUES($1, $2, $3, $4) RETURNING id",
            cb.from_user.id, file_id, mtype, genre
        )
    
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
    
    await cb.message.edit_text("📤 Отправлено на проверку!")
    await state.clear()

# --- КАТАЛОГ ---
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
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👦 Мальчики", callback_data=f"random_{mtype}_boys")],
        [InlineKeyboardButton(text="👧 Девочки", callback_data=f"random_{mtype}_girls")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="catalog")]
    ])
    await cb.message.edit_text(f"Выбери жанр для {'фото' if mtype == 'photo' else 'видео'}:", reply_markup=kb)

@dp.callback_query(F.data.startswith("random_"))
async def get_random_content(cb: types.CallbackQuery):
    parts = cb.data.split("_")
    mtype = parts[1]
    genre = parts[2]
    
    async with db_pool.acquire() as conn:
        user_bal = await conn.fetchval("SELECT balance FROM users WHERE tg_id=$1", cb.from_user.id)
        price = PRICE_PHOTO if mtype == "photo" else PRICE_VIDEO
        
        if user_bal < price:
            return await cb.answer(f"❌ Недостаточно монет! Нужно {price}, у тебя {user_bal}.", show_alert=True)
        
        media = await conn.fetchrow("""
            SELECT id, file_id, media_type FROM media 
            WHERE genre=$1 AND media_type=$2 AND status='approved' 
            AND id NOT IN (SELECT media_id FROM purchases WHERE user_id=$3)
            ORDER BY RANDOM() LIMIT 1
        """, genre, mtype, cb.from_user.id)
        
        if not media:
            return await cb.answer("😢 Нового контента нет.", show_alert=True)
        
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

# --- ОТВЕТ НА ЖАЛОБУ (АНОНИМНО) ---
@dp.callback_query(F.data.startswith("admin_reply:"))
async def admin_reply_start(cb: types.CallbackQuery, state: FSMContext):
    if cb.from_user.id != MODERATOR_ID: return
    parts = cb.data.split(":")
    report_id, user_id = int(parts[1]), int(parts[2])
    await state.update_data(report_id=report_id, target_user=user_id)
    
    await cb.message.answer(f"✍️ Напиши ответ пользователю {user_id} (он придет от имени Администрации):")
    await state.set_state(AdminReplyForm.waiting_for_reply)
    await cb.answer()

@dp.message(AdminReplyForm.waiting_for_reply)
async def admin_reply_send(message: types.Message, state: FSMContext):
    data = await state.get_data()
    target_user = data['target_user']
    report_id = data['report_id']
    
    try:
        await bot.send_message(target_user, f"📩 **Ответ администрации:**\n\n{message.text}", parse_mode="Markdown")
        await message.answer("✅ Ответ отправлен анонимно!")
        
        async with db_pool.acquire() as conn:
            await conn.execute("UPDATE reports SET admin_reply=$1, status='closed' WHERE id=$2", message.text, report_id)
    except Exception as e:
        await message.answer(f"❌ Ошибка: {e}")
    await state.clear()

# --- МОДЕРАЦИЯ (ОДОБРЕНИЕ/ОТКЛОНЕНИЕ) ---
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
        await conn.execute("UPDATE media SET status='rejected' WHERE id=$1", media_id)
    await cb.message.edit_caption(caption=f"❌ Заявка #{media_id} отклонена")

# --- АДМИН-ПАНЕЛЬ (УДАЛЕНИЕ) ---
# --- АДМИН-ПАНЕЛЬ (С ПРОСМОТРОМ) ---
# --- АДМИН-ПАНЕЛЬ (С ЛИСТАНИЕМ) ---
@dp.message(F.text == "⚙️ Админ-панель")
async def admin_panel(message: types.Message):
    if message.from_user.id != MODERATOR_ID: return
    # Начинаем с первой страницы
    await show_admin_page(message.from_user.id, page=0)

# Вспомогательная функция для отображения страницы
async def show_admin_page(chat_id, page):
    limit = 5
    offset = page * limit
    
    async with db_pool.acquire() as conn:
        # Получаем общее количество для понимания, есть ли следующая страница
        total = await conn.fetchval("SELECT COUNT(*) FROM media WHERE status='approved'")
        # Получаем элементы для текущей страницы
        items = await conn.fetch("SELECT id, media_type, genre, file_id FROM media WHERE status='approved' ORDER BY id DESC LIMIT $1 OFFSET $2", limit, offset)
    
    if not items and page > 0:
        return # Если пусто, ничего не делаем
    
    # Кнопки листания (если есть следующая страница или предыдущая)
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"admin_page:{page-1}"))
    if offset + limit < total:
        nav_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"admin_page:{page+1}"))
    
    # Отправляем сообщение с навигацией (если нужно)
    if nav_buttons:
        await bot.send_message(chat_id, f"Страница {page+1} из {(total+limit-1)//limit}", reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav_buttons]))
    
    # Отправляем сами элементы с кнопками удаления
    for item in items:
        genre_ru = "Мальчики" if item['genre'] == 'boys' else "Девочки"
        caption = f"🆔 ID: {item['id']}\nТип: {item['media_type']}\nЖанр: {genre_ru}"
        
        # Кнопка удаления
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🗑 Удалить", callback_data=f"admin_delete:{item['id']}")
        ]])
        
        if item['media_type'] == 'photo':
            await bot.send_photo(chat_id, item['file_id'], caption=caption, reply_markup=kb)
        else:
            await bot.send_video(chat_id, item['file_id'], caption=caption, reply_markup=kb)

# Обработка листания
@dp.callback_query(F.data.startswith("admin_page:"))
async def admin_page_cb(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    page = int(cb.data.split(":")[1])
    await cb.message.delete() # Удаляем старое сообщение с кнопками
    await show_admin_page(cb.from_user.id, page)
    await cb.answer()

# Обработка удаления (остается такой же)
@dp.callback_query(F.data.startswith("admin_delete:"))
async def admin_delete(cb: types.CallbackQuery):
    if cb.from_user.id != MODERATOR_ID: return
    media_id = int(cb.data.split(":")[1])
    
    async with db_pool.acquire() as conn:
        await conn.execute("DELETE FROM media WHERE id=$1", media_id)
        await conn.execute("DELETE FROM purchases WHERE media_id=$1", media_id)
        
    await cb.message.edit_caption(caption=f"❌ Контент #{media_id} БЫЛ УДАЛЕН.", reply_markup=None)
    await cb.answer("Удалено!")

# --- СТАТИСТИКА ДЛЯ АДМИНА ---
@dp.message(Command("stats"))
async def show_stats(message: types.Message):
    if message.from_user.id != MODERATOR_ID:
        return await message.answer("У вас нет прав на эту команду.")
    
    async with db_pool.acquire() as conn:
        total_users = await conn.fetchval("SELECT COUNT(*) FROM users")
        # Активные за последние 7 дней (у кого есть дата регистрации в пределах 7 дней)
        active_users = await conn.fetchval("SELECT COUNT(*) FROM users WHERE created_at > NOW() - INTERVAL '7 days'")
        total_media = await conn.fetchval("SELECT COUNT(*) FROM media")
        pending_media = await conn.fetchval("SELECT COUNT(*) FROM media WHERE status='pending'")
    
    text = (
        "📊 **Статистика бота**\n\n"
        f"👥 Всего пользователей: **{total_users}**\n"
        f"🔥 Активных (7 дней): **{active_users}**\n"
        f"🖼 Всего контента: **{total_media}**\n"
        f"⏳ На модерации: **{pending_media}**\n"
    )
    
    await message.answer(text, parse_mode="Markdown")

async def main():
    await init_db()
    print("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
