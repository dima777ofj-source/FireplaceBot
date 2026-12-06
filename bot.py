import os
import html
import logging
from typing import Optional

from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

load_dotenv()
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
CHANNEL_HANDLE = os.getenv("YOUTUBE_CHANNEL_HANDLE", "@FireplaceRelax-AI").strip()
CHANNEL_URL = os.getenv("YOUTUBE_CHANNEL_URL", "https://www.youtube.com/@FireplaceRelax-AI").strip()

if not BOT_TOKEN or BOT_TOKEN == "PASTE_YOUR_TELEGRAM_BOT_TOKEN_HERE":
    raise RuntimeError("Укажи TELEGRAM_BOT_TOKEN в файле .env")
if not YOUTUBE_API_KEY or YOUTUBE_API_KEY == "PASTE_YOUR_YOUTUBE_API_KEY_HERE":
    raise RuntimeError("Укажи YOUTUBE_API_KEY в файле .env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger(__name__)
youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY, cache_discovery=False)
bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

_channel_cache = None


def fmt_num(value) -> str:
    try:
        return f"{int(value):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "0"


def get_channel():
    global _channel_cache
    if _channel_cache:
        return _channel_cache
    handle = CHANNEL_HANDLE if CHANNEL_HANDLE.startswith("@") else "@" + CHANNEL_HANDLE
    response = youtube.channels().list(
        part="snippet,statistics,contentDetails", forHandle=handle
    ).execute()
    items = response.get("items", [])
    if not items:
        raise RuntimeError(
            f"Канал {handle} не найден. Проверь YOUTUBE_CHANNEL_HANDLE в .env. "
            "Можно указать ID канала вместо handle, но для этого потребуется небольшая настройка кода."
        )
    _channel_cache = items[0]
    return _channel_cache


def get_uploads_playlist_id(channel) -> str:
    return channel["contentDetails"]["relatedPlaylists"]["uploads"]


def get_videos(page_token: Optional[str] = None):
    channel = get_channel()
    playlist_id = get_uploads_playlist_id(channel)
    page = youtube.playlistItems().list(
        part="snippet,contentDetails", playlistId=playlist_id, maxResults=8,
        pageToken=page_token
    ).execute()
    ids = [item.get("contentDetails", {}).get("videoId") for item in page.get("items", [])]
    ids = [video_id for video_id in ids if video_id]
    details = {}
    if ids:
        response = youtube.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
        details = {item["id"]: item for item in response.get("items", [])}
    videos = [details[v_id] for v_id in ids if v_id in details]
    return videos, page.get("nextPageToken")


def main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика канала", callback_data="channel_info")],
        [InlineKeyboardButton(text="🎬 Мои видео", callback_data="videos:0")],
        [InlineKeyboardButton(text="🔗 Открыть YouTube", url=CHANNEL_URL)],
    ])


def video_keyboard(videos, next_token):
    rows = []
    for video in videos:
        title = video.get("snippet", {}).get("title", "Без названия")
        video_id = video["id"]
        rows.append([InlineKeyboardButton(
            text=f"▶ {title[:48]}", callback_data=f"video:{video_id}"
        )])
    nav = []
    if next_token:
        # Page token is encoded in a compact URL-safe form to fit callback_data.
        import base64
        token = base64.urlsafe_b64encode(next_token.encode()).decode().rstrip("=")
        nav.append(InlineKeyboardButton(text="Следующие ➡️", callback_data=f"videos:{token}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_channel_info(target):
    channel = get_channel()
    stats = channel.get("statistics", {})
    title = html.escape(channel.get("snippet", {}).get("title", "YouTube канал"))
    text = (
        f"📊 <b>{title}</b>\n\n"
        f"👥 Подписчики: <b>{fmt_num(stats.get('subscriberCount'))}</b>\n"
        f"🎬 Видео: <b>{fmt_num(stats.get('videoCount'))}</b>\n"
        f"👁 Просмотры канала: <b>{fmt_num(stats.get('viewCount'))}</b>\n\n"
        f"🔗 <a href=\"{html.escape(CHANNEL_URL, quote=True)}\">Открыть канал</a>"
    )
    await target.answer(text, reply_markup=main_keyboard()) if isinstance(target, Message) else await target.message.edit_text(text, reply_markup=main_keyboard())


@dp.message(CommandStart())
async def start(message: Message):
    await message.answer(
        "Привет! 👋\nЯ показываю статистику YouTube-канала <b>FireplaceRelax-AI</b>.\n\n"
        "Команды: /links — ссылка на канал, /info — статистика, /videos — список видео.",
        reply_markup=main_keyboard()
    )


@dp.message(Command("links"))
async def links(message: Message):
    await message.answer(f"🔗 Твой YouTube-канал:\n<a href=\"{html.escape(CHANNEL_URL, quote=True)}\">{html.escape(CHANNEL_URL)}</a>")


@dp.message(Command("info"))
async def info(message: Message):
    try:
        await send_channel_info(message)
    except HttpError as e:
        logger.exception("YouTube API error")
        await message.answer(f"Не удалось получить статистику YouTube. Проверь API-ключ и квоту.\n<code>{html.escape(str(e)[:700])}</code>")
    except Exception as e:
        logger.exception("Channel info error")
        await message.answer(f"Ошибка: {html.escape(str(e)[:700])}")


@dp.message(Command("videos"))
async def videos_command(message: Message):
    await show_videos(message, None)


async def show_videos(message_or_callback, token):
    import base64
    page_token = None
    if token and token != "0":
        try:
            page_token = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        except Exception:
            page_token = token
    videos, next_token = get_videos(page_token)
    if not videos:
        text = "Пока не удалось найти видео на канале."
        if isinstance(message_or_callback, Message):
            await message_or_callback.answer(text)
        else:
            await message_or_callback.message.edit_text(text, reply_markup=main_keyboard())
        return
    lines = ["🎬 <b>Видео канала</b>\nВыбери ролик, чтобы посмотреть статистику и комментарии:"]
    for i, video in enumerate(videos, 1):
        title = html.escape(video.get("snippet", {}).get("title", "Без названия"))
        stats = video.get("statistics", {})
        lines.append(f"\n{i}. {title}\n   👁 {fmt_num(stats.get('viewCount'))}  👍 {fmt_num(stats.get('likeCount'))}  💬 {fmt_num(stats.get('commentCount'))}")
    markup = video_keyboard(videos, next_token)
    if isinstance(message_or_callback, Message):
        await message_or_callback.answer("\n".join(lines), reply_markup=markup)
    else:
        await message_or_callback.message.edit_text("\n".join(lines), reply_markup=markup)


@dp.callback_query(F.data == "menu")
async def menu_callback(callback: CallbackQuery):
    await callback.message.edit_text("Главное меню FireplaceRelax-AI:", reply_markup=main_keyboard())
    await callback.answer()


@dp.callback_query(F.data == "channel_info")
async def channel_info_callback(callback: CallbackQuery):
    try:
        await send_channel_info(callback)
    except Exception as e:
        await callback.message.edit_text(f"Не удалось получить статистику: {html.escape(str(e)[:600])}", reply_markup=main_keyboard())
    await callback.answer()


@dp.callback_query(F.data.startswith("videos:"))
async def videos_callback(callback: CallbackQuery):
    token = callback.data.split(":", 1)[1]
    try:
        await show_videos(callback, token)
    except Exception as e:
        logger.exception("Videos error")
        await callback.message.edit_text(f"Не удалось загрузить видео: {html.escape(str(e)[:600])}", reply_markup=main_keyboard())
    await callback.answer()


@dp.callback_query(F.data.startswith("video:"))
async def video_callback(callback: CallbackQuery):
    video_id = callback.data.split(":", 1)[1]
    try:
        response = youtube.videos().list(part="snippet,statistics", id=video_id).execute()
        items = response.get("items", [])
        if not items:
            await callback.answer("Видео не найдено", show_alert=True)
            return
        video = items[0]
        snippet = video.get("snippet", {})
        stats = video.get("statistics", {})
        title = html.escape(snippet.get("title", "Без названия"))
        url = f"https://www.youtube.com/watch?v={video_id}"
        text = (
            f"🎬 <b>{title}</b>\n\n"
            f"👁 Просмотры: <b>{fmt_num(stats.get('viewCount'))}</b>\n"
            f"👍 Лайки: <b>{fmt_num(stats.get('likeCount'))}</b>\n"
            f"💬 Комментарии: <b>{fmt_num(stats.get('commentCount'))}</b>\n\n"
            f"🔗 <a href=\"{url}\">Открыть видео</a>"
        )
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💬 Посмотреть комментарии", callback_data=f"comments:{video_id}:0")],
            [InlineKeyboardButton(text="⬅️ К списку видео", callback_data="videos:0")],
            [InlineKeyboardButton(text="🏠 В меню", callback_data="menu")],
        ])
        await callback.message.edit_text(text, reply_markup=markup)
    except Exception as e:
        await callback.message.edit_text(f"Ошибка загрузки видео: {html.escape(str(e)[:600])}", reply_markup=main_keyboard())
    await callback.answer()


@dp.callback_query(F.data.startswith("comments:"))
async def comments_callback(callback: CallbackQuery):
    parts = callback.data.split(":")
    video_id = parts[1]
    page_token = parts[2] if len(parts) > 2 else "0"
    try:
        kwargs = dict(part="snippet", videoId=video_id, maxResults=10, textFormat="plainText", order="time")
        if page_token != "0":
            import base64
            kwargs["pageToken"] = base64.urlsafe_b64decode(page_token + "=" * (-len(page_token) % 4)).decode()
        response = youtube.commentThreads().list(**kwargs).execute()
        items = response.get("items", [])
        if not items:
            text = "💬 Комментариев пока нет или они отключены для этого видео."
        else:
            blocks = ["💬 <b>Комментарии к видео</b>"]
            for item in items:
                top = item["snippet"]["topLevelComment"]["snippet"]
                author = html.escape(top.get("authorDisplayName", "Пользователь"))
                body = html.escape(top.get("textDisplay", ""))
                likes = fmt_num(top.get("likeCount", 0))
                replies = item["snippet"].get("totalReplyCount", 0)
                blocks.append(f"\n<b>{author}</b>  👍 {likes}\n{body}\n<em>Ответов: {fmt_num(replies)}</em>")
            text = "\n".join(blocks)
        rows = []
        next_token = response.get("nextPageToken")
        if next_token:
            import base64
            encoded = base64.urlsafe_b64encode(next_token.encode()).decode().rstrip("=")
            rows.append([InlineKeyboardButton(text="Следующие комментарии ➡️", callback_data=f"comments:{video_id}:{encoded}")])
        rows.append([InlineKeyboardButton(text="⬅️ К видео", callback_data=f"video:{video_id}")])
        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except HttpError as e:
        # Comments may be disabled, unavailable, or restricted by the API.
        await callback.message.edit_text(
            "Не удалось получить комментарии. Возможно, они отключены для видео или YouTube API ограничил доступ.\n\n"
            f"<code>{html.escape(str(e)[:500])}</code>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ К видео", callback_data=f"video:{video_id}")]])
        )
    except Exception as e:
        await callback.message.edit_text(f"Ошибка: {html.escape(str(e)[:500])}")
    await callback.answer()


async def main():
    logger.info("Bot started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
