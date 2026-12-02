import os
import json
import time
import sqlite3
import requests

# ================== НАСТРОЙКИ ==================
TOKEN = os.getenv("BOT_TOKEN", "1780245329:C22BfCkKnn6XfytVrEIxU0QUjE_0bObg84y")
API_URL = os.getenv("API_URL", "https://nyxgram.new.tg")
ADMINS = [1780243633, 1780244725]
REVIEWS_CHANNEL = "@LoxssyHelp"                        # канал, куда уходят отзывы
CHANNEL_LINK = "https://nyxgram.new.tg/LoxssyHelp"     # ссылка на канал для кнопки
DB_FILE = "bot.db"
# ВАЖНО: бот должен быть администратором канала с правом публикации сообщений
# ===============================================

# ---------- Кнопки под строкой ввода ----------
B_REQ = "📝 Оставить заявку"
B_REV = "⭐ Отзывы"
B_ADMIN = "🛠 Админ-панель"
B_CANCEL = "❌ Отмена"
B_BACK = "⬅️ Главное меню"
A_NEW = "📥 Новые заявки"
A_HIST = "📋 История заявок"
A_STATS = "📊 Статистика"
A_REV = "💬 Управление отзывами"
A_CAST = "📢 Рассылка"
ADMIN_BTNS = (A_NEW, A_HIST, A_STATS, A_REV, A_CAST)

db = sqlite3.connect(DB_FILE, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS states(user_id INTEGER PRIMARY KEY, state TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS requests(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
    channel TEXT, status TEXT DEFAULT 'new', created INTEGER);
CREATE TABLE IF NOT EXISTS reviews(
    user_id INTEGER PRIMARY KEY, name TEXT, text TEXT, stars INTEGER,
    created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, name TEXT, joined INTEGER);
""")
try:  # миграция старой базы
    db.execute("ALTER TABLE reviews ADD COLUMN channel_msg_id INTEGER")
except sqlite3.OperationalError:
    pass
db.commit()


def api(method, **params):
    try:
        r = requests.post(f"{API_URL}/bot{TOKEN}/{method}", json=params, timeout=60)
        return r.json()
    except Exception as e:
        print("API error:", method, e)
        return {}


def rkb(rows):
    return {"keyboard": [[{"text": t} for t in row] for row in rows], "resize_keyboard": True}


def menu_kb(uid):
    rows = [[B_REQ], [B_REV]]
    if uid in ADMINS:
        rows.append([B_ADMIN])
    return rkb(rows)


def admin_menu_kb():
    return rkb([[A_NEW, A_HIST], [A_STATS, A_REV], [A_CAST], [B_BACK]])


def cancel_kb():
    return rkb([[B_CANCEL]])


def send(chat_id, text, inline=None, reply=None):
    p = {"chat_id": chat_id, "text": text}
    if inline:
        p["reply_markup"] = {"inline_keyboard": inline}
    elif reply:
        p["reply_markup"] = reply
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


START_TEXT = (
    "👋 Добро пожаловать!\n\n"
    "Подавайте заявку, если вы не можете вывести свои звёзды с канала.\n\n"
    "Как это работает: вам нужно будет передать владельца канала, "
    "чтобы я вывел звёзды с канала и передал их вам.\n\n"
    "Для доверия ознакомьтесь с отзывами - кнопка «⭐ Отзывы» внизу."
)


def show_start(chat_id, uid):
    send(chat_id, START_TEXT, reply=menu_kb(uid))


def full_name(u):
    n = (u.get("first_name") or "") + " " + (u.get("last_name") or "")
    return n.strip() or u.get("username") or str(u.get("id"))


def stars_row():
    return [[{"text": f"{i}⭐", "callback_data": f"stars:{i}"} for i in range(1, 6)]]


def admin_kb(rid):
    return [[{"text": "✅ Принять", "callback_data": f"acc:{rid}"},
             {"text": "❌ Отклонить", "callback_data": f"rej:{rid}"}]]


# ---------- Отзывы ----------
def show_reviews(chat_id, uid):
    rows = db.execute(
        "SELECT name,text,stars FROM reviews ORDER BY updated DESC LIMIT 30").fetchall()
    head = "⭐ Отзывы наших клиентов:\n\n"
    foot = f"\n\n📢 Все отзывы также в канале {REVIEWS_CHANNEL}"
    if rows:
        body = ""
        for n, t, s in rows:
            item = f"{'⭐' * s}\n{n}: {t}\n\n"
            if len(head) + len(body) + len(item) + len(foot) > 3800:
                break
            body += item
        text = head + body.rstrip() + foot
    else:
        text = "Отзывов пока нет." + foot
    kb = [[{"text": "📢 Канал с отзывами", "url": CHANNEL_LINK}]]
    if db.execute("SELECT 1 FROM reviews WHERE user_id=?", (uid,)).fetchone():
        kb.append([{"text": "✏️ Изменить мой отзыв", "callback_data": "edit_review"}])
    elif db.execute("SELECT 1 FROM requests WHERE user_id=? AND status='done'", (uid,)).fetchone():
        kb.append([{"text": "✍️ Оставить отзыв", "callback_data": "write_review"}])
    send(chat_id, text, inline=kb)


def save_review(uid, name, text, stars):
    now = int(time.time())
    db.execute(
        """INSERT INTO reviews(user_id,name,text,stars,created,updated) VALUES(?,?,?,?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET name=excluded.name, text=excluded.text,
           stars=excluded.stars, updated=excluded.updated""",
        (uid, name, text, stars, now, now))
    db.commit()


def publish_review(uid):
    """Публикует отзыв в канал; если уже был опубликован - редактирует пост."""
    row = db.execute("SELECT name,text,stars,channel_msg_id FROM reviews WHERE user_id=?",
                     (uid,)).fetchone()
    if not row:
        return
    name, text, stars, mid = row
    post = f"{'⭐' * stars}\n\n{text}\n\n— {name}"
    if mid:
        r = api("editMessageText", chat_id=REVIEWS_CHANNEL, message_id=mid, text=post)
        if r.get("ok") or "not modified" in str(r.get("description", "")):
            return
    r = api("sendMessage", chat_id=REVIEWS_CHANNEL, text=post)
    if r.get("ok"):
        db.execute("UPDATE reviews SET channel_msg_id=? WHERE user_id=?",
                   (r["result"]["message_id"], uid))
        db.commit()
    else:
        for a in ADMINS:
            send(a, f"⚠️ Не удалось опубликовать отзыв в {REVIEWS_CHANNEL}: "
                    f"{r.get('description', 'нет ответа')}\n"
                    "Сделайте бота администратором канала с правом публикации.")


# ---------- Админ-панель ----------
def admin_new(chat_id):
    rows = db.execute("SELECT id,name,channel,user_id FROM requests WHERE status='new'").fetchall()
    if not rows:
        return send(chat_id, "Новых заявок нет.")
    for rid, name, ch, u in rows:
        send(chat_id, f"Заявка #{rid}\nОт: {name} (ID {u})\nКанал: {ch}", inline=admin_kb(rid))


def admin_hist(chat_id):
    rows = db.execute(
        "SELECT id,status,name,channel FROM requests ORDER BY id DESC LIMIT 15").fetchall()
    if not rows:
        return send(chat_id, "Заявок пока нет.")
    icon = {"new": "🕓", "done": "✅", "rejected": "❌"}
    send(chat_id, "📋 Последние заявки:\n\n" + "\n".join(
        f"{icon.get(s, '')} #{i} {n} - {c}" for i, s, n, c in rows))


def admin_stats(chat_id):
    def cnt(table, status=None):
        if status:
            return db.execute(f"SELECT COUNT(*) FROM {table} WHERE status=?", (status,)).fetchone()[0]
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    avg = db.execute("SELECT AVG(stars) FROM reviews").fetchone()[0]
    send(chat_id,
         "📊 Статистика\n\n"
         f"👥 Пользователей: {cnt('users')}\n"
         f"📥 Заявок всего: {cnt('requests')}\n"
         f"🕓 Ожидают: {cnt('requests', 'new')}\n"
         f"✅ Выполнено: {cnt('requests', 'done')}\n"
         f"❌ Отклонено: {cnt('requests', 'rejected')}\n"
         f"⭐ Отзывов: {cnt('reviews')}"
         + (f" (средняя оценка {avg:.1f})" if avg else ""))


def admin_reviews(chat_id):
    rows = db.execute(
        "SELECT user_id,name,text,stars FROM reviews ORDER BY updated DESC LIMIT 10").fetchall()
    if not rows:
        return send(chat_id, "Отзывов пока нет.")
    for u, n, t, s in rows:
        send(chat_id, f"{'⭐' * s}\n{n} (ID {u})\n{t}",
             inline=[[{"text": "🗑 Удалить", "callback_data": f"del:{u}"}]])


# ---------- Сообщения ----------
def on_message(m):
    if "from" not in m or m["chat"].get("type") != "private":
        return
    uid = m["from"]["id"]
    chat_id = m["chat"]["id"]
    text = (m.get("text") or "").strip()
    admin = uid in ADMINS

    db.execute("INSERT OR IGNORE INTO users VALUES(?,?,?)",
               (uid, full_name(m["from"]), int(time.time())))
    db.commit()

    if text.startswith("/start"):
        set_state(uid)
        return show_start(chat_id, uid)

    if text.startswith("/admin") or text == B_ADMIN:
        if admin:
            set_state(uid)
            return send(chat_id, "🛠 Админ-панель", reply=admin_menu_kb())
        return show_start(chat_id, uid)

    if text.startswith("/pending") and admin:
        return admin_new(chat_id)

    if text in (B_CANCEL, B_BACK):
        set_state(uid)
        return send(chat_id, "Главное меню.", reply=menu_kb(uid))

    if text == B_REQ:
        set_state(uid, "wait_channel")
        return send(chat_id, "Введите юзернейм вашего канала, например @mychannel",
                    reply=cancel_kb())

    if text == B_REV:
        return show_reviews(chat_id, uid)

    if admin and text in ADMIN_BTNS:
        set_state(uid)
        if text == A_NEW:
            return admin_new(chat_id)
        if text == A_HIST:
            return admin_hist(chat_id)
        if text == A_STATS:
            return admin_stats(chat_id)
        if text == A_REV:
            return admin_reviews(chat_id)
        if text == A_CAST:
            set_state(uid, "broadcast")
            return send(chat_id, "Отправьте текст рассылки (получат все, кто запускал бота):",
                        reply=cancel_kb())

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
                      "Мы напишем вам, когда она будет обработана.", reply=menu_kb(uid))
        uname = m["from"].get("username")
        for a in ADMINS:
            send(a, f"📥 Новая заявка #{rid}\nОт: {name}"
                    f"{' (@' + uname + ')' if uname else ''}\nID: {uid}\nКанал: {channel}",
                 inline=admin_kb(rid))
        return

    if state == "review_text":
        if not text or len(text) > 800:
            return send(chat_id, "Напишите текст отзыва (до 800 символов).")
        set_state(uid, "review_stars", {"text": text})
        return send(chat_id, "Выберите оценку:", inline=stars_row())

    if state == "broadcast" and admin:
        if not text:
            return send(chat_id, "Отправьте текст рассылки.")
        set_state(uid, "broadcast_confirm", {"text": text})
        return send(chat_id, f"Предпросмотр рассылки:\n\n{text}",
                    inline=[[{"text": "✅ Отправить всем", "callback_data": "cast_ok"},
                             {"text": "❌ Отмена", "callback_data": "cast_no"}]])

    show_start(chat_id, uid)


# ---------- Кнопки (inline) ----------
def on_callback(c):
    uid = c["from"]["id"]
    cid = c["message"]["chat"]["id"]
    mid = c["message"]["message_id"]
    d = c.get("data", "")
    admin = uid in ADMINS
    api("answerCallbackQuery", callback_query_id=c["id"])

    # совместимость со старыми сообщениями
    if d == "menu":
        set_state(uid)
        return show_start(cid, uid)
    if d == "new_request":
        set_state(uid, "wait_channel")
        return send(cid, "Введите юзернейм вашего канала, например @mychannel",
                    reply=cancel_kb())
    if d == "reviews":
        return show_reviews(cid, uid)

    if d == "write_review":
        set_state(uid, "review_text", {})
        return send(cid, "Напишите текст вашего отзыва:", reply=cancel_kb())

    if d == "edit_review":
        row = db.execute("SELECT text,stars FROM reviews WHERE user_id=?", (uid,)).fetchone()
        if not row:
            return
        set_state(uid, "review_text", {})
        return send(cid, f"Ваш текущий отзыв ({row[1]}⭐):\n{row[0]}\n\n"
                         "Напишите новый текст отзыва:", reply=cancel_kb())

    if d.startswith("stars:"):
        state, data = get_state(uid)
        if state != "review_stars":
            return
        stars = int(d.split(":")[1])
        save_review(uid, full_name(c["from"]), data["text"], stars)
        set_state(uid)
        publish_review(uid)
        return send(cid, "Спасибо за отзыв! Он добавлен в раздел «Отзывы» и опубликован "
                         f"в канале {REVIEWS_CHANNEL} ⭐\n"
                         "Изменить его можно в разделе «Отзывы».", reply=menu_kb(uid))

    if d.startswith(("acc:", "rej:")):
        if not admin:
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
                          "Пожалуйста, оставьте отзыв - напишите его текст сообщением:",
                 reply=cancel_kb())
        else:
            db.execute("UPDATE requests SET status='rejected' WHERE id=?", (rid,))
            db.commit()
            api("editMessageText", chat_id=cid, message_id=mid,
                text=f"❌ Заявка #{rid} ({channel}) отклонена админом {who}.")
            send(user_id, f"❌ Ваша заявка #{rid} была отклонена.", reply=menu_kb(user_id))
        return

    if d.startswith("del:") and admin:
        target = int(d[4:])
        row = db.execute("SELECT channel_msg_id FROM reviews WHERE user_id=?", (target,)).fetchone()
        if row and row[0]:
            api("deleteMessage", chat_id=REVIEWS_CHANNEL, message_id=row[0])
        db.execute("DELETE FROM reviews WHERE user_id=?", (target,))
        db.commit()
        return api("editMessageText", chat_id=cid, message_id=mid, text="🗑 Отзыв удалён.")

    if d in ("cast_ok", "cast_no") and admin:
        state, data = get_state(uid)
        set_state(uid)
        if d == "cast_no" or state != "broadcast_confirm":
            api("editMessageText", chat_id=cid, message_id=mid, text="Рассылка отменена.")
            return send(cid, "🛠 Админ-панель", reply=admin_menu_kb())
        api("editMessageText", chat_id=cid, message_id=mid, text="⏳ Отправляю...")
        ok = fail = 0
        for (u,) in db.execute("SELECT user_id FROM users").fetchall():
            r = send(u, data["text"])
            if r.get("ok"):
                ok += 1
            else:
                fail += 1
            time.sleep(0.05)
        return send(cid, f"📢 Рассылка завершена.\nДоставлено: {ok}\nНе доставлено: {fail}",
                    reply=admin_menu_kb())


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
