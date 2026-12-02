import os
import json
import time
import sqlite3
import requests
from datetime import datetime, timezone, timedelta

# ================== НАСТРОЙКИ ==================
TOKEN = os.getenv("BOT_TOKEN", "1780245329:C22BfCkKnn6XfytVrEIxU0QUjE_0bObg84y")
API_URL = os.getenv("API_URL", "https://nyxgram.new.tg")
ADMINS = [1780243633, 1780244725]
REVIEWS_CHANNEL = os.getenv("REVIEWS_CHANNEL", "@LoxssyHelp")  # @юзернейм или числовой ID канала
CHANNEL_LINK = "https://nyxgram.new.tg/LoxssyHelp"     # ссылка на канал для кнопки
DB_FILE = "bot.db"
TZ_HOURS = 3   # часовой пояс для даты отзывов (3 = Москва)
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
A_SYNC = "🔄 Отзывы в канал"
ADMIN_BTNS = (A_NEW, A_HIST, A_STATS, A_REV, A_CAST, A_SYNC)

db = sqlite3.connect(DB_FILE, check_same_thread=False)
db.executescript("""
CREATE TABLE IF NOT EXISTS states(user_id INTEGER PRIMARY KEY, state TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS requests(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, name TEXT,
    channel TEXT, status TEXT DEFAULT 'new', created INTEGER);
CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, name TEXT, joined INTEGER);
""")
REVIEWS_SQL = """CREATE TABLE IF NOT EXISTS reviews(
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, request_id INTEGER UNIQUE,
    name TEXT, text TEXT, stars INTEGER, created INTEGER, updated INTEGER,
    channel_msg_id INTEGER)"""

_cols = [r[1] for r in db.execute("PRAGMA table_info(reviews)")]
if _cols and "request_id" not in _cols:  # миграция со старой версии (1 отзыв на человека)
    db.execute("ALTER TABLE reviews RENAME TO reviews_old")
    db.execute(REVIEWS_SQL)
    _has_msg = "channel_msg_id" in _cols
    for r in db.execute("SELECT user_id,name,text,stars,created,updated,"
                        + ("channel_msg_id" if _has_msg else "NULL")
                        + " FROM reviews_old").fetchall():
        rid = db.execute(
            "SELECT id FROM requests WHERE user_id=? AND status='done' AND id NOT IN "
            "(SELECT request_id FROM reviews WHERE request_id IS NOT NULL) ORDER BY id LIMIT 1",
            (r[0],)).fetchone()
        db.execute("INSERT INTO reviews(user_id,request_id,name,text,stars,created,updated,"
                   "channel_msg_id) VALUES(?,?,?,?,?,?,?,?)",
                   (r[0], rid[0] if rid else None, r[1], r[2], r[3], r[4], r[5], r[6]))
else:
    db.execute(REVIEWS_SQL)
db.commit()


def fmt(ts):
    tz = timezone(timedelta(hours=TZ_HOURS))
    return datetime.fromtimestamp(ts, tz).strftime("%d.%m.%Y %H:%M")


def free_requests(uid):
    """Выполненные заявки пользователя, по которым ещё нет отзыва."""
    return [r[0] for r in db.execute(
        "SELECT id FROM requests WHERE user_id=? AND status='done' AND id NOT IN "
        "(SELECT request_id FROM reviews WHERE request_id IS NOT NULL) ORDER BY id", (uid,))]


def api(method, **params):
    try:
        r = requests.post(f"{API_URL}/bot{TOKEN}/{method}", json=params, timeout=60)
        return r.json()
    except Exception as e:
        print("API error:", method, e)
        return {}


_chan_cache = {}


def chan():
    """Числовой ID канала. NyxGram не принимает @юзернейм в sendMessage (CHAT_ID_INVALID),
    поэтому ID получаем через getChat и запоминаем."""
    if REVIEWS_CHANNEL in _chan_cache:
        return _chan_cache[REVIEWS_CHANNEL]
    if not str(REVIEWS_CHANNEL).startswith("@"):
        return REVIEWS_CHANNEL
    r = api("getChat", chat_id=REVIEWS_CHANNEL)
    if r.get("ok") and r["result"].get("id"):
        _chan_cache[REVIEWS_CHANNEL] = r["result"]["id"]
        return r["result"]["id"]
    return REVIEWS_CHANNEL


def rkb(rows):
    return {"keyboard": [[{"text": t} for t in row] for row in rows], "resize_keyboard": True}


def menu_kb(uid):
    rows = [[B_REQ], [B_REV]]
    if uid in ADMINS:
        rows.append([B_ADMIN])
    return rkb(rows)


def admin_menu_kb():
    return rkb([[A_NEW, A_HIST], [A_STATS, A_REV], [A_CAST, A_SYNC], [B_BACK]])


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
        "SELECT name,text,stars,created,updated FROM reviews ORDER BY created DESC LIMIT 40"
    ).fetchall()
    head = "⭐ Отзывы наших клиентов:\n\n"
    foot = f"\n\n📢 Все отзывы также в канале {REVIEWS_CHANNEL}"
    if rows:
        body = ""
        for n, t, s_, cr, up in rows:
            mark = f" (изменён {fmt(up)})" if up and up != cr else ""
            item = f"{'⭐' * s_}  🕒 {fmt(cr)}{mark}\n{n}: {t}\n\n"
            if len(head) + len(body) + len(item) + len(foot) > 3800:
                break
            body += item
        text = head + body.rstrip() + foot
    else:
        text = "Отзывов пока нет." + foot
    kb = [[{"text": "📢 Канал с отзывами", "url": CHANNEL_LINK}]]
    if free_requests(uid):
        kb.append([{"text": "✍️ Оставить отзыв", "callback_data": "write_review"}])
    if db.execute("SELECT 1 FROM reviews WHERE user_id=?", (uid,)).fetchone():
        kb.append([{"text": "✏️ Изменить мой отзыв", "callback_data": "edit_review"}])
    send(chat_id, text, inline=kb)


def publish_review(review_id, notify=True):
    """Публикует отзыв в канал; если уже был опубликован - редактирует пост.
    Возвращает (успех, текст ошибки)."""
    row = db.execute("SELECT name,text,stars,created,updated,channel_msg_id FROM reviews "
                     "WHERE id=?", (review_id,)).fetchone()
    if not row:
        return False, "отзыв не найден"
    name, text, stars, cr, up, mid = row
    post = f"{'⭐' * stars}\n\n{text}\n\n— {name}\n🕒 {fmt(cr)}"
    if up and up != cr:
        post += f" (изменён {fmt(up)})"
    if mid:
        r = api("editMessageText", chat_id=chan(), message_id=mid, text=post)
        if r.get("ok") or "not modified" in str(r.get("description", "")):
            return True, None
    r = api("sendMessage", chat_id=chan(), text=post)
    if r.get("ok"):
        db.execute("UPDATE reviews SET channel_msg_id=? WHERE id=?",
                   (r["result"]["message_id"], review_id))
        db.commit()
        return True, None
    err = f"{r.get('error_code', '')} {r.get('description', 'нет ответа от API')}".strip()
    print("Публикация в канал не удалась:", err)
    if notify:
        for adm in ADMINS:
            send(adm, f"⚠️ Не удалось опубликовать отзыв в {REVIEWS_CHANNEL}:\n{err}\n\n"
                      "Отправьте боту /checkchannel для диагностики.")
    return False, err


def sync_reviews(chat_id):
    ids = [r[0] for r in db.execute(
        "SELECT id FROM reviews WHERE channel_msg_id IS NULL ORDER BY created")]
    if not ids:
        return send(chat_id, "Все отзывы уже опубликованы в канале.")
    ok = 0
    for i in ids:
        res, err = publish_review(i, notify=False)
        if not res:
            return send(chat_id, f"Опубликовано: {ok} из {len(ids)}.\nОшибка: {err}\n"
                                 "Запустите /checkchannel для диагностики.")
        ok += 1
        time.sleep(0.5)
    send(chat_id, f"✅ Опубликовано отзывов в канале: {ok}")


def check_channel(chat_id):
    lines = []
    me = api("getMe")
    bot_id = (me.get("result") or {}).get("id")
    if me.get("ok"):
        lines.append(f"Бот: @{me['result'].get('username')} (id {bot_id})")
    else:
        lines.append(f"getMe: {me.get('description', 'нет ответа от API')}")
    lines.append(f"Канал в настройках: {REVIEWS_CHANNEL}")
    ch = api("getChat", chat_id=chan())
    if ch.get("ok"):
        r = ch["result"]
        lines.append(f"✅ Канал найден: {r.get('title')} (id {r.get('id')}, тип {r.get('type')})")
    else:
        lines.append(f"❌ getChat: {ch.get('error_code', '')} {ch.get('description', 'нет ответа')}")
    if bot_id:
        mem = api("getChatMember", chat_id=chan(), user_id=bot_id)
        if mem.get("ok"):
            m = mem["result"]
            lines.append(f"Права бота в канале: статус {m.get('status')}, "
                         f"публикация сообщений: {m.get('can_post_messages')}")
        else:
            lines.append(f"❌ getChatMember: {mem.get('error_code', '')} "
                         f"{mem.get('description', 'нет ответа')}")
    lines.append(f"ID для отправки: {chan()}")
    t = api("sendMessage", chat_id=chan(), text="✅ Проверка связи с ботом")
    if t.get("ok"):
        lines.append("✅ Тестовое сообщение в канал отправлено")
        api("deleteMessage", chat_id=chan(), message_id=t["result"]["message_id"])
    else:
        lines.append(f"❌ sendMessage: {t.get('error_code', '')} {t.get('description', 'нет ответа')}")
    send(chat_id, "🔎 Диагностика канала\n\n" + "\n".join(lines))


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
        "SELECT id,user_id,name,text,stars,created FROM reviews ORDER BY created DESC LIMIT 10"
    ).fetchall()
    if not rows:
        return send(chat_id, "Отзывов пока нет.")
    for i, u, n, t, st, cr in rows:
        send(chat_id, f"{'⭐' * st}  🕒 {fmt(cr)}\n{n} (ID {u})\n{t}",
             inline=[[{"text": "🗑 Удалить", "callback_data": f"del:{i}"}]])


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

    if text.startswith("/checkchannel") and admin:
        return check_channel(chat_id)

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
        if text == A_SYNC:
            return sync_reviews(chat_id)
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
        send(chat_id, "✅ Заявка отправлена администраторам на рассмотрение.\n"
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
        set_state(uid, "review_stars", {**data, "text": text})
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

    if d == "write_review":      # совместимость со старыми сообщениями
        free = free_requests(uid)
        d = f"write:{free[0]}" if free else "none"
    if d == "edit_review":
        mine = db.execute("SELECT id,stars,created FROM reviews WHERE user_id=? "
                          "ORDER BY created DESC LIMIT 10", (uid,)).fetchall()
        if not mine:
            d = "none"
        elif len(mine) == 1:
            d = f"edit:{mine[0][0]}"
        else:
            return send(cid, "Какой отзыв изменить?",
                        inline=[[{"text": f"{'⭐' * st} · {fmt(cr)}",
                                  "callback_data": f"edit:{i}"}] for i, st, cr in mine])
    if d == "none":
        return send(cid, "Отзыв можно оставить только после выполненной заявки.")

    if d.startswith("write:"):
        rid = int(d[6:])
        if rid not in free_requests(uid):
            return send(cid, "По этой заявке отзыв уже оставлен или она ещё не выполнена.")
        set_state(uid, "review_text", {"request_id": rid})
        return send(cid, "Напишите текст вашего отзыва:", reply=cancel_kb())

    if d.startswith("edit:"):
        row = db.execute("SELECT text,stars FROM reviews WHERE id=? AND user_id=?",
                         (int(d[5:]), uid)).fetchone()
        if not row:
            return
        set_state(uid, "review_text", {"edit_id": int(d[5:])})
        return send(cid, f"Ваш текущий отзыв ({row[1]}⭐):\n{row[0]}\n\n"
                         "Напишите новый текст отзыва:", reply=cancel_kb())

    if d.startswith("stars:"):
        state, data = get_state(uid)
        if state != "review_stars":
            return
        stars = int(d.split(":")[1])
        now = int(time.time())
        if "edit_id" in data:
            rv = data["edit_id"]
            db.execute("UPDATE reviews SET text=?, stars=?, name=?, updated=? "
                       "WHERE id=? AND user_id=?",
                       (data["text"], stars, full_name(c["from"]), now, rv, uid))
            db.commit()
        else:
            rid = data.get("request_id")
            if rid not in free_requests(uid):
                set_state(uid)
                return send(cid, "По этой заявке отзыв уже оставлен.", reply=menu_kb(uid))
            cur = db.execute(
                "INSERT INTO reviews(user_id,request_id,name,text,stars,created,updated) "
                "VALUES(?,?,?,?,?,?,?)",
                (uid, rid, full_name(c["from"]), data["text"], stars, now, now))
            db.commit()
            rv = cur.lastrowid
        set_state(uid)
        publish_review(rv)
        return send(cid, "Спасибо за отзыв! Он добавлен в раздел «Отзывы» и опубликован "
                         f"в канале {REVIEWS_CHANNEL} ⭐\n"
                         "Изменить его можно в разделе «Отзывы».", reply=menu_kb(uid))

    if d.startswith(("acc:", "rej:")):
        if not admin:
            return
        act, rid = d.split(":")
        rid = int(rid)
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
            if get_state(user_id)[0] is None:
                set_state(user_id, "review_text", {"request_id": rid})
                send(user_id, "✅ Ваша заявка выполнена!\n\n"
                              "Пожалуйста, оставьте отзыв - напишите его текст сообщением:",
                     reply=cancel_kb())
            else:
                send(user_id, "✅ Ваша заявка выполнена!\n\nОставьте отзыв:",
                     inline=[[{"text": "✍️ Оставить отзыв",
                               "callback_data": f"write:{rid}"}]])
        else:
            db.execute("UPDATE requests SET status='rejected' WHERE id=?", (rid,))
            db.commit()
            api("editMessageText", chat_id=cid, message_id=mid,
                text=f"❌ Заявка #{rid} ({channel}) отклонена админом {who}.")
            send(user_id, "❌ Ваша заявка была отклонена.", reply=menu_kb(user_id))
        return

    if d.startswith("del:") and admin:
        row = db.execute("SELECT channel_msg_id FROM reviews WHERE id=?", (int(d[4:]),)).fetchone()
        if row and row[0]:
            api("deleteMessage", chat_id=chan(), message_id=row[0])
        db.execute("DELETE FROM reviews WHERE id=?", (int(d[4:]),))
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
