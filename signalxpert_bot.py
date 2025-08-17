import os
import logging
import re
import uuid
from typing import Dict, Set

from telegram import Update
from telegram.ext import (
    Application, ApplicationBuilder,
    CommandHandler, MessageHandler,
    ContextTypes, filters
)

# ----- Logging -----
logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("signalxpert")

# ----- Config -----
BOT_TOKEN = os.getenv("BOT_TOKEN")  # or hardcode for quick test: BOT_TOKEN = "123456:ABC-DEF"

# Put admin USERNAMES here (no @). Case-insensitive check.
ADMIN_USERNAMES = {u.lower() for u in ["the_Mardini", "tarekonchain"]}

# Filled at runtime when admins press /start (their numeric IDs)
ADMIN_IDS: Set[int] = set()

# Ticket routing: ticket -> original user id
TICKETS: Dict[str, int] = {}

WELCOME = (
    "Thanks for using SignalXpert Creator.\n"
    "Please enter the pairs you would like to get signals on."
)

FORWARD_HEADER = (
    "📨 New request for signals\n"
    "From: {name} (id:{uid})\n"
    "Username: @{uname}\n"
    "Ticket: {ticket}\n"
    "Message:\n{text}\n\n"
    "➡️ Admins: reply to THIS message to send your response back to the user."
)
TICKET_PATTERN = re.compile(r"Ticket:\s*([0-9a-fA-F-]{6,})")

# ----- Helpers -----
def user_is_listed_admin(update: Update) -> bool:
    u = update.effective_user
    if not u:
        return False
    uname = (u.username or "").lower()
    return uname in ADMIN_USERNAMES

def is_admin_id(user_id: int) -> bool:
    return user_id in ADMIN_IDS

async def send_to_admins(context: ContextTypes.DEFAULT_TYPE, text: str) -> int:
    """Send a message to all registered admins. Returns count of successes."""
    ok = 0
    if not ADMIN_IDS:
        log.warning("No registered admin IDs yet; cannot DM admins.")
        return ok
    for admin_id in list(ADMIN_IDS):
        try:
            await context.bot.send_message(chat_id=admin_id, text=text)
            ok += 1
        except Exception as e:
            log.warning(f"Failed to DM admin {admin_id}: {e}")
    return ok

# ----- Handlers -----
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Greets users. If the chatter is an admin (by username), register their ID."""
    if update.message:
        # If this username is in the admin list, register their numeric ID now.
        if user_is_listed_admin(update):
            ADMIN_IDS.add(update.effective_user.id)
            log.info(f"Registered admin: @{update.effective_user.username} -> {update.effective_user.id}")
            await update.message.reply_text("✅ You’re registered as an admin.")
            return
        # Normal user greeting
        await update.message.reply_text(WELCOME)

async def adminlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Let admins see which admin IDs are registered."""
    if not user_is_listed_admin(update):
        return
    ids_str = ", ".join(str(i) for i in sorted(ADMIN_IDS)) or "(none)"
    await update.message.reply_text(f"👥 Registered admin IDs: {ids_str}")

async def capture_user_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Any text from a non-admin user becomes a ticket and is forwarded to admins."""
    if not update.message or not update.effective_user:
        return
    user = update.effective_user
    uid = user.id
    txt = (update.message.text or "").strip()
    if not txt:
        return

    # Ignore messages from registered admins here (they should reply via the forwarded ticket)
    if is_admin_id(uid):
        return

    ticket = uuid.uuid4().hex[:8]
    TICKETS[ticket] = uid

    await update.message.reply_text(
        "✅ Got it! I’ve sent your request to the SignalXpert creators. "
        "You’ll receive their response here."
    )

    header = FORWARD_HEADER.format(
        name=(user.full_name or "Unknown"),
        uid=uid,
        uname=(user.username or "no_username"),
        ticket=ticket,
        text=txt,
    )

    sent = await send_to_admins(context, header)
    log.info(f"Forwarded user ticket {ticket} to {sent} admin(s).")

    # If no admins are registered yet, let the user know discreetly
    if sent == 0:
        await update.message.reply_text(
            "⚠️ Heads up: no admins are registered with the bot yet. "
            "Ask them to press Start in a private chat with the bot."
        )

async def admin_reply_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admins reply to the forwarded ticket; bot relays the reply back to the original user."""
    msg = update.message
    if not msg or not msg.from_user:
        return
    if not is_admin_id(msg.from_user.id):
        return
    if msg.reply_to_message is None or not msg.reply_to_message.text:
        return

    m = TICKET_PATTERN.search(msg.reply_to_message.text)
    if not m:
        return

    ticket = m.group(1)
    user_id = TICKETS.get(ticket)
    if not user_id:
        await msg.reply_text("⚠️ Couldn’t find the original user for this ticket.")
        return

    try:
        await context.bot.send_message(
            chat_id=user_id,
            text="📬 Response from SignalXpert creator:\n\n" + (msg.text or "")
        )
        await msg.reply_text("✅ Sent to the user.")
    except Exception as e:
        await msg.reply_text(f"❌ Failed to message the user: {e}")

# ----- Main -----
def main():
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is missing. Set it via setx or hardcode it in the file.")

    application = ApplicationBuilder().token(BOT_TOKEN).build()

    # Handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("adminlist", adminlist))  # optional helper
    application.add_handler(MessageHandler(filters.REPLY & filters.TEXT, admin_reply_router))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, capture_user_request))

    # Run bot (simple, compatible)
    application.run_polling(allowed_updates=["message"])

if __name__ == "__main__":
    main()