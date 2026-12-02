import os
import json
import time
import sqlite3
import requests

# ================== НАСТРОЙКИ ==================
TOKEN = os.getenv("BOT_TOKEN", "1780245329:C22BfCkKnn6XfytVrEIxU0QUjE_0bObg84y")
# Адрес сервера NyxGram Bot API (формат как у Telegram)
API_URL = os.getenv("API_URL", "https://nyxgram.new.tg")
ADMINS = [1780243633, 1780244725]
DB_FILE = "bot.db"
# Запросы идут на: {API_URL}/bot{TOKEN}/{метод}
# ===============================================

db = sqlite3.connect(DB_FILE, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS states(user_id INTEGER PRIMARY KEY, state TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS requests(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
    channel TEXT, status TEXT DEFAULT 'new', created INTEGER);
CREATE TABLE IF NOT EXISTS reviews(
    user_id INTEGER PRIMARY KEY, name TEXT, text TEXT, stars INTEGER,
    created INTEGER, updated INTEGER);
""")
db.commit()


def api(method, **params):
    try:
        r = requests.post(f"{API_URL}/bot{TOKEN}/{method}", json=params, timeout=60)
        return r.json()
    except Exception as e:
        print("API error:", method, e)
        return {}


def send(chat_id, text, kb=None):
    p = {"chat_id": chat_id, "text": text}
    if kb:
        p["reply_markup"] = {"inline_keyboard": kb}
    return api("sendMessage", **p)


def set_state(uid, state=None, data=None):
    if state is None:
        db.execute("DELETE FROM states WHERE user_id=?", (uid,))
    else:
        db.execute("REPLACE INTO states VALUES(?,?,?)", (uid, state, json.dumps(data or {})))
    db.commit()


def get_state(uid):
    row = db.execute("SELECT state,data FROM states WHERE user_id=?", (uid,)).fetchone()
    return (row[0], json.loads(row[1])) if row else (None, {})


MAIN_KB = [
    [{"text": "📝 Оставить заявку", "callback_data": "new_request"}],
    [{"text": "⭐ Отзывы", "callback_data": "reviews"}],
]

START_TEXT = (
    "👋 Добро пожаловать!\n\n"
    "Подавайте заявку, если вы не можете вывести свои звёзды с канала.\n\n"
    "Как это работает: вам нужно будет передать владельца канала, "
    "чтобы я вывел звёзды с канала и передал их вам.\n\n"
    "Для доверия ознакомьтесь с отзывами - кнопка ниже."
)


def show_start(chat_id):
    send(chat_id, START_TEXT, MAIN_KB)


def full_name(u):
    n = (u.get("first_name") or "") + " " + (u.get("last_name") or "")
    return n.strip() or u.get("username") or str(u.get("id"))


def stars_row():
    return [[{"text": f"{i}⭐", "callback_data": f"stars:{i}"} for i in range(1, 6)]]


# ---------- Отзывы ----------
def show_reviews(chat_id, uid):
    rows = db.execute(
        "SELECT name,text,stars FROM reviews ORDER BY updated DESC LIMIT 15").fetchall()
    if rows:
        text = "⭐ Отзывы наших клиентов:\n\n" + "\n\n".join(
            f"{'⭐' * s}\n{n}: {t}" for n, t, s in rows)
    else:
        text = "Отзывов пока нет."
    kb = []
    if db.execute("SELECT 1 FROM reviews WHERE user_id=?", (uid,)).fetchone():
        kb.append([{"text": "✏️ Изменить мой отзыв", "callback_data": "edit_review"}])
    kb.append([{"text": "⬅️ В меню", "callback_data": "menu"}])
    send(chat_id, text[:4000], kb)


def save_review(uid, name, text, stars):
    now = int(time.time())
    old = db.execute("SELECT created FROM reviews WHERE user_id=?", (uid,)).fetchone()
    db.execute("REPLACE INTO reviews VALUES(?,?,?,?,?,?)",
               (uid, name, text, stars, old[0] if old else now, now))
    db.commit()


# ---------- Обработка сообщений ----------
def on_message(m):
    uid = m["from"]["id"]
    chat_id = m["chat"]["id"]
    text = (m.get("text") or "").strip()

    if text.startswith("/start"):
        set_state(uid)
        return show_start(chat_id)

    if text.startswith("/pending") and uid in ADMINS:
        rows = db.execute("SELECT id,name,channel FROM requests WHERE status='new'").fetchall()
        if not rows:
            return send(chat_id, "Новых заявок нет.")
        for rid, name, ch in rows:
            send(chat_id, f"Заявка #{rid}\nОт: {name}\nКанал: {ch}", admin_kb(rid))
        return

    state, data = get_state(uid)

    if state == "wait_channel":
        if not text or len(text) > 100:
            return send(chat_id, "Отправьте юзернейм канала, например @mychannel")
        channel = text if text.startswith(("@", "http")) else "@" + text
        name = full_name(m["from"])
        cur = db.execute("INSERT INTO requests(user_id,name,channel,created) VALUES(?,?,?,?)",
                         (uid, name, channel, int(time.time())))
        db.commit()
        rid = cur.lastrowid
        set_state(uid)
        send(chat_id, f"✅ Заявка #{rid} отправлена администраторам на рассмотрение.\n"
                      "Мы напишем вам, когда она будет обработана.",
             [[{"text": "⬅️ В меню", "callback_data": "menu"}]])
        uname = m["from"].get("username")
        for a in ADMINS:
            send(a, f"📥 Новая заявка #{rid}\nОт: {name}"
                    f"{' (@' + uname + ')' if uname else ''}\nID: {uid}\nКанал: {channel}",
                 admin_kb(rid))
        return

    if state == "review_text":
        if not text or len(text) > 800:
            return send(chat_id, "Напишите текст отзыва (до 800 символов).")
        set_state(uid, "review_stars", {"text": text})
        return send(chat_id, "Выберите оценку:", stars_row())

    show_start(chat_id)


def admin_kb(rid):
    return [[{"text": "✅ Принять", "callback_data": f"acc:{rid}"},
             {"text": "❌ Отклонить", "callback_data": f"rej:{rid}"}]]


# ---------- Обработка кнопок ----------
def on_callback(c):
    uid = c["from"]["id"]
    cid = c["message"]["chat"]["id"]
    mid = c["message"]["message_id"]
    d = c.get("data", "")
    api("answerCallbackQuery", callback_query_id=c["id"])

    if d == "menu":
        set_state(uid)
        return show_start(cid)

    if d == "new_request":
        set_state(uid, "wait_channel")
        return send(cid, "Введите юзернейм вашего канала, например @mychannel")

    if d == "reviews":
        return show_reviews(cid, uid)

    if d == "edit_review":
        row = db.execute("SELECT text,stars FROM reviews WHERE user_id=?", (uid,)).fetchone()
        if not row:
            return
        set_state(uid, "review_text", {})
        return send(cid, f"Ваш текущий отзыв ({row[1]}⭐):\n{row[0]}\n\n"
                         "Напишите новый текст отзыва:")

    if d.startswith("stars:"):
        state, data = get_state(uid)
        if state != "review_stars":
            return
        stars = int(d.split(":")[1])
        save_review(uid, full_name(c["from"]), data["text"], stars)
        set_state(uid)
        return send(cid, "Спасибо за отзыв! Он добавлен в раздел «Отзывы» ⭐\n"
                         "Изменить его можно в разделе «Отзывы».",
                    [[{"text": "⭐ Отзывы", "callback_data": "reviews"}]])

    if d.startswith(("acc:", "rej:")):
        if uid not in ADMINS:
            return
        act, rid = d.split(":")
        row = db.execute("SELECT user_id,channel,status FROM requests WHERE id=?",
                         (int(rid),)).fetchone()
        if not row:
            return
        user_id, channel, status = row
        if status != "new":
            return api("editMessageText", chat_id=cid, message_id=mid,
                       text=f"Заявка #{rid} уже обработана ({status}).")
        who = full_name(c["from"])
        if act == "acc":
            db.execute("UPDATE requests SET status='done' WHERE id=?", (rid,))
            db.commit()
            api("editMessageText", chat_id=cid, message_id=mid,
                text=f"✅ Заявка #{rid} ({channel}) принята админом {who}.")
            set_state(user_id, "review_text", {"request_id": rid})
            send(user_id, f"✅ Ваша заявка #{rid} выполнена!\n\n"
                          "Пожалуйста, оставьте отзыв - напишите его текст сообщением:")
        else:
            db.execute("UPDATE requests SET status='rejected' WHERE id=?", (rid,))
            db.commit()
            api("editMessageText", chat_id=cid, message_id=mid,
                text=f"❌ Заявка #{rid} ({channel}) отклонена админом {who}.")
            send(user_id, f"❌ Ваша заявка #{rid} была отклонена.",
                 [[{"text": "⬅️ В меню", "callback_data": "menu"}]])


def main():
    print("Бот запущен")
    offset = 0
    while True:
        res = api("getUpdates", offset=offset, timeout=30,
                  allowed_updates=["message", "callback_query"])
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            try:
                if "message" in u:
                    on_message(u["message"])
                elif "callback_query" in u:
                    on_callback(u["callback_query"])
            except Exception as e:
                print("Ошибка обработки:", e)
        if not res:
            time.sleep(3)


if __name__ == "__main__":
    main()
