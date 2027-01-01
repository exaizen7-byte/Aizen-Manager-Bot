import asyncio, logging, os, time

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import ChatPermissions, Message
from sqlalchemy import select

from .db import Chat, KnownUser, Member, connect, remember
from .logic import escalation, parse_args

router = Router()
router.message.filter(F.chat.type.in_({"group", "supergroup"}))
warn_lock = asyncio.Lock()  # one bot process only (long polling)
seen: dict[int, str | None] = {}
ALIASES = {"b": "ban", "sb": "ban", "db": "ban", "m": "mute", "d": "del"}

async def track(handler, message: Message, data):
    user = message.from_user
    if user and not user.is_bot:
        name = user.username.lower() if user.username else None
        if user.id not in seen or seen[user.id] != name:
            await remember(data["sessions"], user.id, name)
            seen[user.id] = name
    return await handler(message, data)

async def retry(make_request, bot, method):
    for _ in range(3):
        try:
            return await make_request(bot, method)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
    return await make_request(bot, method)

async def allowed(message: Message, bot: Bot, right: str) -> bool:
    if message.sender_chat:
        await message.answer("Anonymous/channel senders can't be verified. Post as yourself.")
        return False
    m = await bot.get_chat_member(message.chat.id, message.from_user.id)
    if m.status == "creator" or (m.status == "administrator" and getattr(m, right, False)):
        return True
    await message.answer(f"You need the admin right: {right}.")
    return False

def replied(message: Message):
    r = message.reply_to_message
    return None if r is None or r.forum_topic_created else r

async def restrict(bot, chat_id, user_id, can_send: bool, until=None):
    if can_send:
        perms = (await bot.get_chat(chat_id)).permissions
    else:
        perms = ChatPermissions(**{f: False for f in ChatPermissions.model_fields})
    await bot.restrict_chat_member(chat_id, user_id, perms,
        use_independent_chat_permissions=True, until_date=until)

async def get_row(s, model, **key):
    row = await s.get(model, key)
    if row is None:
        row = model(**key)
        s.add(row)
        await s.flush()
    return row

async def warn(message, bot, sessions, user_id, reason):
    chat_id = message.chat.id
    async with warn_lock, sessions.begin() as s:
        chat = await get_row(s, Chat, chat_id=chat_id)
        member = await get_row(s, Member, chat_id=chat_id, user_id=user_id)
        member.warns += 1
        text = f"Warned {user_id} ({member.warns}/{chat.warn_limit}). {reason}"
        action = escalation(member.warns, chat.warn_limit, member.strikes)
        if action:
            # a Telegram failure raises here and rolls the warning back
            if action == "mute":
                await restrict(bot, chat_id, user_id, False, int(time.time()) + 86400)
            else:
                await bot.ban_chat_member(chat_id, user_id)
            member.warns, member.strikes = 0, member.strikes + 1
            text += f"\nLimit reached: {'muted for 1 day' if action == 'mute' else 'banned'}."
    await message.answer(text)

@router.message(Command("ban", "tban", "unban", "mute", "tmute", "unmute", "kick",
                        "warn", "warns", "resetwarns"))
@router.message(Command("b", "sb", "db", "m", prefix="/."))
async def moderate(message: Message, command: CommandObject, bot: Bot, sessions):
    if not await allowed(message, bot, "can_restrict_members"):
        return
    typed, chat_id, reply = command.command.lower(), message.chat.id, replied(message)
    name = ALIASES.get(typed, typed)
    if typed in ("sb", "db") and not await allowed(message, bot, "can_delete_messages"):
        return
    if typed == "db" and not reply:
        return await message.answer("Reply to the message to delete and ban.")
    try:
        target, seconds, reason = parse_args(command.args, reply is not None, name in ("tban", "tmute"))
        if reply:
            if reply.sender_chat:
                raise ValueError("That message was sent as a channel or anonymous admin.")
            user_id = reply.from_user.id
        elif target.isascii() and target.isdigit():
            user_id = int(target)
        else:
            async with sessions() as s:
                user_id = await s.scalar(select(KnownUser.user_id).where(
                    KnownUser.username == target.removeprefix("@").lower()))
            if user_id is None:
                raise ValueError("I haven't seen that username. Reply to them or use their ID.")
    except ValueError as e:
        return await message.answer(str(e))

    if name in ("ban", "tban", "mute", "tmute", "kick", "warn"):
        target_member = await bot.get_chat_member(chat_id, user_id)
        if user_id == bot.id or target_member.status in ("creator", "administrator"):
            return await message.answer("I won't act against an admin or myself.")

    until = int(time.time()) + seconds if seconds else None
    if name == "warn":
        return await warn(message, bot, sessions, user_id, reason)
    if name in ("warns", "resetwarns"):
        async with warn_lock, sessions.begin() as s:
            member = await get_row(s, Member, chat_id=chat_id, user_id=user_id)
            if name == "resetwarns":
                member.warns = member.strikes = 0
            count = member.warns
        return await message.answer(f"{user_id}: {count} warning(s).")
    if name in ("ban", "tban"):
        await bot.ban_chat_member(chat_id, user_id, until_date=until)
        if typed == "db":
            await reply.delete()
        if typed in ("sb", "db"):
            await message.delete()
        if typed == "sb":
            return
    elif name == "unban":
        await bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
    elif name in ("mute", "tmute"):
        await restrict(bot, chat_id, user_id, False, until)
    elif name == "unmute":
        await restrict(bot, chat_id, user_id, True)
    elif name == "kick":
        await bot.ban_chat_member(chat_id, user_id)
        await bot.unban_chat_member(chat_id, user_id)
    await message.answer(f"Done: /{name} {user_id}. {reason}")

RIGHTS = {"del": "can_delete_messages", "purge": "can_delete_messages",
          "pin": "can_pin_messages", "unpin": "can_pin_messages"}

@router.message(Command(*RIGHTS))
@router.message(Command("d", prefix="/."))
async def messages(message: Message, command: CommandObject, bot: Bot):
    typed, chat_id, reply = command.command.lower(), message.chat.id, replied(message)
    name = ALIASES.get(typed, typed)
    if not await allowed(message, bot, RIGHTS[name]):
        return
    if not reply:
        return await message.answer("Reply to a message.")
    if name == "pin":
        await reply.pin()
    elif name == "unpin":
        await reply.unpin()
    elif name == "del":
        await reply.delete()
        await message.delete()
    else:
        ids = list(range(reply.message_id, message.message_id + 1))
        if len(ids) > 1000 or message.is_topic_message:
            return await message.answer("Purge is limited to 1000 messages, outside forum topics.")
        for i in range(0, len(ids), 100):
            await bot.delete_messages(chat_id, ids[i:i + 100])

@router.message(Command("rules", "setrules", "setwarnlimit"))
async def config(message: Message, command: CommandObject, bot: Bot, sessions):
    name, value = command.command.lower(), (command.args or "").strip()
    if name != "rules" and not await allowed(message, bot, "can_change_info"):
        return
    if name == "setwarnlimit" and value not in [str(n) for n in range(2, 11)]:
        return await message.answer("Use /setwarnlimit 2-10.")
    async with sessions.begin() as s:
        chat = await get_row(s, Chat, chat_id=message.chat.id)
        if name == "setrules":
            chat.rules = value[:3500]
        elif name == "setwarnlimit":
            chat.warn_limit = int(value)
        rules = chat.rules
    await message.answer((rules or "No rules set.") if name == "rules" else "Saved.")

@router.message(Command("adminlist", "report", "help", "start"))
async def info(message: Message, command: CommandObject, bot: Bot):
    name = command.command.lower()
    if name in ("help", "start"):
        return await message.answer(
            "Aizen Bot €\nModeration: /ban /tban /unban /mute /tmute /unmute /kick\n"
            "Shortcuts (/ or .): b ban, m mute, d delete, sb silent ban, db delete+ban\n"
            "Warnings: /warn /warns /resetwarns /setwarnlimit\n"
            "Messages: /del /purge /pin /unpin /report\nGroup: /rules /setrules /adminlist")
    admins = [a.user for a in await bot.get_chat_administrators(message.chat.id) if not a.user.is_bot]
    if name == "adminlist":
        return await message.answer("Admins:\n" + "\n".join(a.full_name for a in admins))
    if not replied(message):
        return await message.answer("Reply to the message you want to report.")
    mentions = " ".join(a.mention_html() for a in admins[:5])
    await message.reply(f"Reported to admins: {mentions}", parse_mode="HTML")

@router.errors()
async def on_error(event):
    logging.error("Update failed", exc_info=event.exception)
    message = event.update.message
    if message and isinstance(event.exception, TelegramAPIError):
        await message.answer("Telegram refused that. Check my admin rights and the target.")

async def main():
    logging.basicConfig(level=logging.INFO)
    engine, sessions = await connect(os.environ["DATABASE_URL"])
    bot = Bot(os.environ["BOT_TOKEN"])
    bot.session.middleware(retry)
    dp = Dispatcher(sessions=sessions)
    dp.message.outer_middleware(track)
    dp.include_router(router)
    try:
        await dp.start_polling(bot)
    finally:
        await engine.dispose()

if __name__ == "__main__":
    asyncio.run(main())
