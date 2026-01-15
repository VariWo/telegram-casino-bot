import os
import asyncio
import json
import random
import logging
from datetime import datetime, timedelta, UTC
from typing import Dict, List, Tuple

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import Message
from aiogram.filters import Command
from aiogram.enums import ChatType
from aiohttp import web

# ========== КОНФИГУРАЦИЯ ==========
# Получаем токен из переменных окружения
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "8513545850:AAFHxFuXOSPo7tYLGZxW4KUOi0D8lZ6dHAQ")

bot = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Структуры данных
queues: Dict[int, List[Dict]] = {}
users_data: Dict[Tuple[int, int], Dict] = {}
queues_lock = asyncio.Lock()
users_lock = asyncio.Lock()

# Файлы для сохранения
SAVE_FILE_QUEUES = "/data/queues.json" if os.path.exists("/data") else "queues.json"
SAVE_FILE_USERS = "/data/users.json" if os.path.exists("/data") else "users.json"

# Константы для экономики
STARTING_BALANCE = 1000
DAILY_REWARD = 100
MAX_BET = 10000


# ========== PERSISTENCE ==========
def load_data():
    """Загрузка данных из файлов"""
    global queues, users_data

    try:
        # Создаем директорию /data если используем Render Disk
        data_dir = "/data" if os.path.exists("/data") else "."

        queues_file = os.path.join(data_dir, "queues.json")
        users_file = os.path.join(data_dir, "users.json")

        if os.path.exists(queues_file):
            with open(queues_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                queues = {int(k): v for k, v in data.items()}
        else:
            queues = {}
            with open(queues_file, "w", encoding="utf-8") as f:
                json.dump({}, f)

    except Exception as e:
        logger.error(f"Ошибка при загрузке очередей: {e}")
        queues = {}

    try:
        data_dir = "/data" if os.path.exists("/data") else "."
        users_file = os.path.join(data_dir, "users.json")

        if os.path.exists(users_file):
            with open(users_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                users_data = {
                    tuple(map(int, k.split(":"))): v
                    for k, v in data.items()
                }
        else:
            users_data = {}
            with open(users_file, "w", encoding="utf-8") as f:
                json.dump({}, f)

    except Exception as e:
        logger.error(f"Ошибка при загрузке данных пользователей: {e}")
        users_data = {}


async def save_queues():
    """Сохранение очередей"""
    try:
        data_dir = "/data" if os.path.exists("/data") else "."
        queues_file = os.path.join(data_dir, "queues.json")

        tmp_file = queues_file + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(queues, f, ensure_ascii=False, indent=2)

        os.replace(tmp_file, queues_file)
    except Exception as e:
        logger.error(f"Ошибка при сохранении очередей: {e}")


async def save_users():
    """Сохранение данных пользователей"""
    try:
        data_dir = "/data" if os.path.exists("/data") else "."
        users_file = os.path.join(data_dir, "users.json")

        tmp_file = users_file + ".tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            data = {f"{k[0]}:{k[1]}": v for k, v in users_data.items()}
            json.dump(data, f, ensure_ascii=False, indent=2)

        os.replace(tmp_file, users_file)
    except Exception as e:
        logger.error(f"Ошибка при сохранении данных пользователей: {e}")


# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========
def format_mention(user_id: int, name: str) -> str:
    """Форматирование упоминания пользователя"""
    safe_name = (name.replace("&", "&amp;")
                 .replace("<", "&lt;")
                 .replace(">", "&gt;"))
    return f"<a href='tg://user?id={user_id}'>{safe_name}</a>"


def get_moscow_time() -> datetime:
    """Получить текущее московское время (UTC+3)"""
    utc_now = datetime.now(UTC)
    return utc_now + timedelta(hours=3)


async def is_chat_admin(chat_id: int, user_id: int) -> bool:
    """Проверка, является ли пользователь администратором"""
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return member.status in ["creator", "administrator"]
    except Exception:
        return False


async def get_user_data(chat_id: int, user_id: int) -> Dict:
    """Получить или создать данные пользователя"""
    key = (chat_id, user_id)

    async with users_lock:
        if key not in users_data:
            users_data[key] = {
                "balance": STARTING_BALANCE,
                "last_daily": None,
                "total_won": 0,
                "total_lost": 0,
                "games_played": 0
            }
            await save_users()

        return users_data[key]


async def update_user_balance(chat_id: int, user_id: int, amount: int, is_win: bool = None) -> int:
    """Обновить баланс пользователя и вернуть новый баланс"""
    user_data = await get_user_data(chat_id, user_id)

    async with users_lock:
        user_data["balance"] += amount

        if is_win is not None:
            user_data["games_played"] += 1
            if amount > 0:
                user_data["total_won"] += amount
            else:
                user_data["total_lost"] += abs(amount)

        await save_users()
        return user_data["balance"]


# ========== КОМАНДЫ ==========
@dp.message(Command(commands=["start"]))
async def cmd_start(message: Message):
    """Команда /start"""
    await message.reply(
        "🎰 <b>Бот с очередями и казино!</b>\n\n"
        "📌 <b>Очереди:</b>\n"
        "/join - встать в очередь\n"
        "/leave - выйти из очереди\n"
        "/list - посмотреть очередь\n"
        "/clear - очистить очередь (админы)\n\n"
        "🎮 <b>Казино:</b>\n"
        "/balance - мой баланс\n"
        "/daily - ежедневная награда\n"
        "/top - топ игроков чата\n"
        "/coin [сумма] [орёл/решка] - подбросить монетку\n"
        "/dice [сумма] [1-6] - бросить кубик\n"
        "/slots [сумма] - игровые автоматы\n"
        "/give [@юзер] [сумма] - передать деньги\n\n"
        "⚙️ <b>Админ-команды:</b>\n"
        "/addmoney [@юзер] [сумма] - выдать деньги\n"
        "/resetmoney [@юзер] - сбросить баланс"
    )


@dp.message(Command(commands=["join"]))
async def cmd_join(message: Message):
    """Команда /join"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда /join работает только в группе.")
        return

    chat_id = message.chat.id
    user = message.from_user

    async with queues_lock:
        q = queues.setdefault(chat_id, [])
        if any(u["id"] == user.id for u in q):
            await message.reply("Вы уже в очереди.")
            return

        q.append({"id": user.id, "name": user.full_name})
        await save_queues()
        pos = len(q)

    await message.reply(f"{format_mention(user.id, user.full_name)} добавлен(а) в очередь. Позиция: {pos}")


@dp.message(Command(commands=["leave"]))
async def cmd_leave(message: Message):
    """Команда /leave"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда /leave работает только в группе.")
        return

    chat_id = message.chat.id
    user = message.from_user

    async with queues_lock:
        q = queues.get(chat_id, [])
        new_q = [u for u in q if u["id"] != user.id]

        if len(new_q) == len(q):
            await message.reply("Вы не в очереди.")
            return

        queues[chat_id] = new_q
        await save_queues()

    await message.reply(f"{format_mention(user.id, user.full_name)} удалён(а) из очереди.")


@dp.message(Command(commands=["list"]))
async def cmd_list(message: Message):
    """Команда /list"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда /list работает только в группе.")
        return

    chat_id = message.chat.id

    async with queues_lock:
        q = queues.get(chat_id, [])
        if not q:
            await message.reply("Очередь пуста.")
            return

        lines = []
        for idx, u in enumerate(q, start=1):
            lines.append(f"{idx}. {format_mention(u['id'], u['name'])}")

        text = "<b>Текущая очередь:</b>\n" + "\n".join(lines)

    await message.reply(text)


@dp.message(Command(commands=["clear"]))
async def cmd_clear(message: Message):
    """Команда /clear"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда /clear работает только в группе.")
        return

    chat_id = message.chat.id
    user = message.from_user

    if not await is_chat_admin(chat_id, user.id):
        await message.reply("Команда доступна только администраторам чата.")
        return

    async with queues_lock:
        if chat_id in queues and queues[chat_id]:
            queues[chat_id] = []
            await save_queues()
            await message.reply("Очередь очищена администратором.")
        else:
            await message.reply("Очередь и так пуста.")


# ========== КАЗИНО КОМАНДЫ ==========
@dp.message(Command(commands=["balance", "bal"]))
async def cmd_balance(message: Message):
    """Команда /balance"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда работает только в группе.")
        return

    user_data = await get_user_data(message.chat.id, message.from_user.id)

    stats = (
        f"💰 <b>Ваш баланс:</b> {user_data['balance']} монет\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Сыграно игр: {user_data['games_played']}\n"
        f"• Всего выиграно: {user_data['total_won']}\n"
        f"• Всего проиграно: {user_data['total_lost']}\n"
    )

    if user_data['games_played'] > 0:
        win_rate = (user_data['total_won'] / (user_data['total_won'] + user_data['total_lost'])) * 100
        stats += f"• Процент выигрыша: {win_rate:.1f}%"

    await message.reply(stats)


@dp.message(Command(commands=["daily"]))
async def cmd_daily(message: Message):
    """Команда /daily"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда работает только в группе.")
        return

    user_data = await get_user_data(message.chat.id, message.from_user.id)
    now = get_moscow_time()

    if user_data["last_daily"]:
        last_daily = datetime.fromisoformat(user_data["last_daily"])
        if (now - last_daily).days < 1:
            next_daily = (last_daily + timedelta(days=1)).strftime("%H:%M")
            await message.reply(f"⏰ Вы уже получали награду сегодня. Следующая через {next_daily}")
            return

    new_balance = await update_user_balance(
        message.chat.id,
        message.from_user.id,
        DAILY_REWARD
    )

    async with users_lock:
        user_data["last_daily"] = now.isoformat()
        await save_users()

    await message.reply(
        f"🎁 <b>Ежедневная награда!</b>\n"
        f"Вы получили: {DAILY_REWARD} монет\n"
        f"💰 <b>Текущий баланс:</b> {new_balance}"
    )


@dp.message(Command(commands=["coin", "coinflip"]))
async def cmd_coin(message: Message):
    """Команда /coin"""
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await message.reply("Команда работает только в группе.")
        return

    args = message.text.split()
    if len(args) < 3:
        await message.reply(
            "❌ <b>Использование:</b>\n"
            "/coin [ставка] [орёл/решка]\n"
            "<i>Пример: /coin 100 орел</i>"
        )
        return

    try:
        bet = int(args[1])
        if bet <= 0:
            await message.reply("❌ Ставка должна быть положительным числом!")
            return
        if bet > MAX_BET:
            await message.reply(f"❌ Максимальная ставка: {MAX_BET} монет")
            return
    except ValueError:
        await message.reply("❌ Ставка должна быть числом!")
        return

    choice = args[2].lower()
    if choice not in ["орёл", "орел", "орёлка", "орла", "орлик", "решка", "решку", "решка"]:
        await message.reply("❌ Выберите: орёл или решка")
        return

    # Нормализуем выбор
    if choice in ["орёл", "орел", "орёлка", "орла", "орлик"]:
        user_choice = "орёл"
    else:
        user_choice = "решка"

    # Проверяем баланс
    user_data = await get_user_data(message.chat.id, message.from_user.id)
    if user_data["balance"] < bet:
        await message.reply(f"❌ Недостаточно монет! Ваш баланс: {user_data['balance']}")
        return

    # Вычитаем ставку
    await update_user_balance(message.chat.id, message.from_user.id, -bet)

    # Играем
    result = random.choice(["орёл", "решка"])
    win = result == user_choice

    # Эмодзи для визуализации
    if result == "орёл":
        emoji = "🦅"
    else:
        emoji = "🪙"

    if win:
        win_amount = bet * 2  # Выигрыш 2x
        new_balance = await update_user_balance(
            message.chat.id,
            message.from_user.id,
            win_amount,
            is_win=True
        )
        await message.reply(
            f"{emoji} <b>Результат: {result}!</b>\n"
            f"🎉 <b>Вы выиграли {win_amount} монет!</b>\n"
            f"💰 <b>Новый баланс:</b> {new_balance}"
        )
    else:
        await update_user_balance(
            message.chat.id,
            message.from_user.id,
            0,
            is_win=False
        )
        await message.reply(
            f"{emoji} <b>Результат: {result}!</b>\n"
            f"😢 <b>Вы проиграли {bet} монет</b>\n"
            f"💰 <b>Ваш баланс:</b> {user_data['balance'] - bet}"
        )


# ========== WEB SERVER FOR HEALTH CHECKS ==========
async def health_check(request):
    """Эндпоинт для проверки здоровья"""
    return web.json_response({
        "status": "ok",
        "service": "telegram-casino-bot",
        "timestamp": datetime.now().isoformat(),
        "queues_count": len(queues),
        "users_count": len(users_data)
    })


async def start_web_server():
    """Запуск веб-сервера для health checks"""
    app = web.Application()
    app.router.add_get('/health', health_check)
    app.router.add_get('/', health_check)

    runner = web.AppRunner(app)
    await runner.setup()

    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()

    logger.info(f"🌐 Web server started on port {port}")
    return runner


# ========== BACKGROUND TASKS ==========
async def midnight_clear_task():
    """Фоновая задача: очистка очередей в полночь по МСК"""
    await asyncio.sleep(10)  # Ждем запуска бота

    while True:
        now = get_moscow_time()

        # Вычисляем время до следующей полуночи
        next_midnight = (now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        seconds = (next_midnight - now).total_seconds()

        try:
            await asyncio.sleep(seconds)
        except asyncio.CancelledError:
            break

        # Очищаем очереди
        async with queues_lock:
            chat_ids = [cid for cid, q in queues.items() if q]
            for cid in chat_ids:
                try:
                    await bot.send_message(
                        chat_id=cid,
                        text="⏰ Автоматическая очистка очереди — 00:00 (MSK). Очередь была сброшена."
                    )
                except Exception as e:
                    logger.error(f"Не удалось отправить сообщение в чат {cid}: {e}")

            # Очищаем все очереди
            for cid in list(queues.keys()):
                queues[cid] = []
            await save_queues()

        logger.info("✅ Очереди очищены в полночь")


# ========== MAIN ==========
async def main():
    """Основная функция запуска"""
    logger.info("🚀 Starting Telegram Casino Bot...")

    # Загружаем данные
    load_data()
    logger.info(f"📊 Loaded: {len(queues)} queues, {len(users_data)} users")

    # Запускаем веб-сервер для health checks
    web_runner = await start_web_server()

    # Запускаем фоновые задачи
    background_tasks = [
        asyncio.create_task(midnight_clear_task())
    ]

    try:
        # Запускаем бота
        logger.info("🤖 Bot is starting polling...")
        await dp.start_polling(bot, skip_updates=True)
    except Exception as e:
        logger.error(f"❌ Bot crashed: {e}", exc_info=True)
    finally:
        # Очистка при завершении
        logger.info("🛑 Shutting down...")

        for task in background_tasks:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        await web_runner.cleanup()
        await bot.session.close()
        logger.info("✅ Bot stopped gracefully")


if __name__ == "__main__":
    # Проверка обязательных переменных
    if not TOKEN:
        logger.error("❌ TELEGRAM_BOT_TOKEN is not set!")
        exit(1)

    # Запуск приложения
    asyncio.run(main())