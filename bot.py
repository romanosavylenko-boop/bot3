import asyncio
from datetime import datetime
import logging
import sqlite3
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# Твій токен
TOKEN = "9033504163:AAFAYrGLgkS0G3YfS-pTkWZOYs7tYBpD-6w"

logging.basicConfig(level=logging.INFO)
router = Router()
bot = Bot(token=TOKEN)
dp = Dispatcher()

GROUP_LABELS = {
    "nova_poshta": "📮 Нова Пошта",
    "clients": "🚚 Відвантаження клієнтам",
}


def format_group_label(group_code: str | None) -> str:
  return GROUP_LABELS.get(group_code or "", "📦 Загальне")


# --- РОБОТА З БАЗОЮ ДАНИХ SQLITE ---
def init_db():
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT,
            role TEXT
        )
    """)
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT,
            manager_id INTEGER,
            status TEXT,
            created_at TEXT,
            completed_at TEXT,
            photo_id TEXT,
            file_id TEXT,
            file_type TEXT,
            delivery_group TEXT DEFAULT 'nova_poshta',
            ttn_file_id TEXT,
            ttn_file_name TEXT,
            ttn_uploaded_at TEXT,
            ttn_file_type TEXT DEFAULT 'document'
        )
    """)
  cursor.execute("PRAGMA table_info(orders)")
  columns = [row[1] for row in cursor.fetchall()]
  if "delivery_group" not in columns:
    cursor.execute(
        "ALTER TABLE orders ADD COLUMN delivery_group TEXT DEFAULT"
        " 'nova_poshta'"
    )
  if "ttn_file_id" not in columns:
    cursor.execute("ALTER TABLE orders ADD COLUMN ttn_file_id TEXT")
  if "ttn_file_name" not in columns:
    cursor.execute("ALTER TABLE orders ADD COLUMN ttn_file_name TEXT")
  if "ttn_uploaded_at" not in columns:
    cursor.execute("ALTER TABLE orders ADD COLUMN ttn_uploaded_at TEXT")
  if "ttn_file_type" not in columns:
    cursor.execute(
        "ALTER TABLE orders ADD COLUMN ttn_file_type TEXT DEFAULT 'document'"
    )

  cursor.execute("""
        CREATE TABLE IF NOT EXISTS order_workers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            worker_id INTEGER,
            is_done INTEGER DEFAULT 0,
            completed_at TEXT,
            UNIQUE(order_id, worker_id)
        )
    """)
  cursor.execute("""
        CREATE TABLE IF NOT EXISTS order_comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER,
            worker_id INTEGER,
            comment TEXT,
            created_at TEXT
        )
    """)
  conn.commit()
  conn.close()


def set_user_role(user_id: int, full_name: str, role: str):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT INTO users (user_id, full_name, role) 
        VALUES (?, ?, ?) 
        ON CONFLICT(user_id) DO UPDATE SET role=excluded.role, full_name=excluded.full_name
    """,
      (user_id, full_name, role),
  )
  conn.commit()
  conn.close()


def get_user_role(user_id: int):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute("SELECT role FROM users WHERE user_id = ?", (user_id,))
  row = cursor.fetchone()
  conn.close()
  return row[0] if row else None


def get_users_by_role(role: str):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute("SELECT user_id FROM users WHERE role = ?", (role,))
  rows = cursor.fetchall()
  conn.close()
  return [row[0] for row in rows]


def get_all_workers():
  return get_users_by_role("worker")


def get_all_logisticians():
  return get_users_by_role("logist")


def create_order(
    text: str,
    manager_id: int,
    delivery_group: str = "nova_poshta",
    photo_id: str = None,
    file_id: str = None,
    file_type: str = None,
) -> int:
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  created_time = datetime.now().strftime("%Y-%m-%d %H:%M")
  cursor.execute(
      """
        INSERT INTO orders (text, manager_id, status, created_at, completed_at, photo_id, file_id, file_type, delivery_group) 
        VALUES (?, ?, 'Нове', ?, NULL, ?, ?, ?, ?)
    """,
      (
          text,
          manager_id,
          created_time,
          photo_id,
          file_id,
          file_type,
          delivery_group,
      ),
  )
  order_id = cursor.lastrowid
  conn.commit()
  conn.close()
  return order_id


def get_order(order_id: int):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT order_id, text, manager_id, status, created_at, completed_at,
               photo_id, file_id, file_type, delivery_group,
               ttn_file_id, ttn_file_name, ttn_uploaded_at, ttn_file_type
        FROM orders WHERE order_id = ?
    """,
      (order_id,),
  )
  row = cursor.fetchone()
  conn.close()
  if row:
    return {
        "order_id": row[0],
        "text": row[1],
        "manager_id": row[2],
        "status": row[3],
        "created_at": row[4],
        "completed_at": row[5],
        "photo_id": row[6],
        "file_id": row[7],
        "file_type": row[8],
        "delivery_group": row[9] or "nova_poshta",
        "ttn_file_id": row[10],
        "ttn_file_name": row[11],
        "ttn_uploaded_at": row[12],
        "ttn_file_type": row[13] or "document",
    }
  return None


def attach_order_ttn(
    order_id: int,
    ttn_file_id: str,
    ttn_file_name: str,
    ttn_file_type: str = "document",
):
  now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        UPDATE orders
        SET ttn_file_id = ?, ttn_file_name = ?, ttn_uploaded_at = ?, ttn_file_type = ?
        WHERE order_id = ?
    """,
      (ttn_file_id, ttn_file_name, now_str, ttn_file_type, order_id),
  )
  conn.commit()
  conn.close()


async def send_ttn_attachment(
    chat_id: int, order: dict, caption: str, reply_markup=None
):
  ttn_file_id = order.get("ttn_file_id")
  if not ttn_file_id:
    return
  ttn_type = order.get("ttn_file_type") or "document"
  if ttn_type == "photo":
    await bot.send_photo(
        chat_id,
        photo=ttn_file_id,
        caption=caption[:1024],
        parse_mode="Markdown",
        reply_markup=reply_markup,
    )
  else:
    await bot.send_document(
        chat_id,
        document=ttn_file_id,
        caption=caption[:1024],
        parse_mode="Markdown",
        reply_markup=reply_markup,
    )


def get_orders_with_ttn(limit: int = 30):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT order_id
        FROM orders
        WHERE ttn_file_id IS NOT NULL AND ttn_file_id != ''
        ORDER BY order_id DESC
        LIMIT ?
    """,
      (limit,),
  )
  ids = [r[0] for r in cursor.fetchall()]
  conn.close()
  return [get_order(oid) for oid in ids if get_order(oid)]


async def notify_order_creator(order: dict, text: str):
  creator_id = order.get("manager_id")
  if not creator_id:
    return
  try:
    await bot.send_message(creator_id, text, parse_mode="Markdown")
  except Exception:
    pass


async def notify_logisticians(text: str):
  for logist_id in get_all_logisticians():
    try:
      await bot.send_message(logist_id, text, parse_mode="Markdown")
    except Exception:
      pass


def get_order_workers(order_id: int):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT ow.worker_id, u.full_name, ow.is_done
        FROM order_workers ow
        LEFT JOIN users u ON ow.worker_id = u.user_id
        WHERE ow.order_id = ?
    """,
      (order_id,),
  )
  rows = cursor.fetchall()
  conn.close()
  return rows


def add_order_comment(order_id: int, worker_id: int, comment: str):
  now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT INTO order_comments (order_id, worker_id, comment, created_at)
        VALUES (?, ?, ?, ?)
    """,
      (order_id, worker_id, comment, now_str),
  )
  conn.commit()
  conn.close()


def get_order_comments(order_id: int):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT u.full_name, oc.comment, oc.created_at
        FROM order_comments oc
        LEFT JOIN users u ON oc.worker_id = u.user_id
        WHERE oc.order_id = ?
        ORDER BY oc.id ASC
    """,
      (order_id,),
  )
  rows = cursor.fetchall()
  conn.close()
  return rows


def get_recent_comments_with_orders(limit: int = 25):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT DISTINCT oc.order_id
        FROM order_comments oc
        ORDER BY oc.id DESC
        LIMIT ?
    """,
      (limit,),
  )
  order_ids = [r[0] for r in cursor.fetchall()]
  conn.close()
  return [get_order(oid) for oid in order_ids if get_order(oid)]


def join_order_work(order_id: int, worker_id: int) -> bool:
  order = get_order(order_id)
  if not order or order["status"] in ("Зібране", "Відвантажено"):
    return False

  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT OR IGNORE INTO order_workers (order_id, worker_id, is_done)
        VALUES (?, ?, 0)
    """,
      (order_id, worker_id),
  )
  cursor.execute(
      """
        UPDATE orders SET status = 'Збирається' WHERE order_id = ? AND status = 'Нове'
    """,
      (order_id,),
  )
  conn.commit()
  conn.close()
  return True


def mark_order_done_by_worker(order_id: int, worker_id: int):
  now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT OR IGNORE INTO order_workers (order_id, worker_id, is_done, completed_at)
        VALUES (?, ?, 1, ?)
    """,
      (order_id, worker_id, now_str),
  )
  cursor.execute(
      """
        UPDATE order_workers
        SET is_done = 1,
            completed_at = COALESCE(completed_at, ?)
        WHERE order_id = ?
    """,
      (now_str, order_id),
  )
  cursor.execute(
      """
        UPDATE orders
        SET status = 'Зібране', completed_at = ?
        WHERE order_id = ? AND status != 'Відвантажено'
    """,
      (now_str, order_id),
  )
  conn.commit()
  conn.close()


def mark_order_shipped(order_id: int, worker_id: int):
  now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        INSERT OR IGNORE INTO order_workers (order_id, worker_id, is_done, completed_at)
        VALUES (?, ?, 1, ?)
    """,
      (order_id, worker_id, now_str),
  )
  cursor.execute(
      """
        UPDATE order_workers
        SET is_done = 1,
            completed_at = COALESCE(completed_at, ?)
        WHERE order_id = ?
    """,
      (now_str, order_id),
  )
  cursor.execute(
      """
        UPDATE orders
        SET status = 'Відвантажено', completed_at = COALESCE(completed_at, ?)
        WHERE order_id = ?
    """,
      (now_str, order_id),
  )
  conn.commit()
  conn.close()


def get_worker_active_orders(worker_id: int):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT DISTINCT o.order_id, o.text, o.status, o.photo_id, o.file_id, o.file_type, o.delivery_group
        FROM orders o
        JOIN order_workers ow ON o.order_id = ow.order_id
        WHERE ow.worker_id = ? AND ow.is_done = 0 AND o.status NOT IN ('Зібране', 'Відвантажено')
    """,
      (worker_id,),
  )
  rows = cursor.fetchall()
  conn.close()
  return rows


def get_all_warehouse_tasks(limit: int = 25):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()
  cursor.execute(
      """
        SELECT order_id
        FROM orders
        ORDER BY CASE WHEN status = 'Відвантажено' THEN 1 ELSE 0 END, order_id DESC
        LIMIT ?
    """,
      (limit,),
  )
  ids = [r[0] for r in cursor.fetchall()]
  conn.close()
  return [get_order(oid) for oid in ids if get_order(oid)]


def get_warehouse_stats():
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()

  cursor.execute(
      "SELECT COUNT(*) FROM orders WHERE status IN ('Зібране', 'Відвантажено')"
  )
  total_orders_done = cursor.fetchone()[0] or 0

  cursor.execute("""
        SELECT u.full_name, COUNT(DISTINCT ow.order_id) as done_count
        FROM users u
        LEFT JOIN order_workers ow ON u.user_id = ow.worker_id AND ow.is_done = 1
        WHERE u.role = 'worker' OR ow.is_done = 1
        GROUP BY u.user_id
        ORDER BY done_count DESC, u.full_name ASC
    """)
  rows = cursor.fetchall()
  conn.close()

  total_worker_contributions = sum(r[1] for r in rows)
  stats_list = []
  for full_name, done_count in rows:
    pct = (
        (done_count / total_worker_contributions * 100.0)
        if total_worker_contributions > 0
        else 0.0
    )
    stats_list.append((full_name or "Працівник", done_count, pct))

  return total_orders_done, stats_list


def get_filtered_orders(filter_type: str):
  conn = sqlite3.connect("warehouse_bot.db")
  cursor = conn.cursor()

  if filter_type == "active":
    cursor.execute("""
            SELECT order_id, text, status, created_at, delivery_group
            FROM orders
            WHERE status NOT IN ('Зібране', 'Відвантажено')
            ORDER BY order_id DESC
        """)
  elif filter_type == "done":
    cursor.execute("""
            SELECT order_id, text, status, created_at, delivery_group
            FROM orders
            WHERE status IN ('Зібране', 'Відвантажено')
            ORDER BY order_id DESC
        """)
  elif filter_type == "np":
    cursor.execute("""
            SELECT order_id, text, status, created_at, delivery_group
            FROM orders
            WHERE delivery_group = 'nova_poshta'
            ORDER BY order_id DESC
            LIMIT 25
        """)
  elif filter_type == "clients":
    cursor.execute("""
            SELECT order_id, text, status, created_at, delivery_group
            FROM orders
            WHERE delivery_group = 'clients'
            ORDER BY order_id DESC
            LIMIT 25
        """)
  else:
    cursor.execute("""
            SELECT order_id, text, status, created_at, delivery_group
            FROM orders
            ORDER BY order_id DESC
            LIMIT 25
        """)

  rows = cursor.fetchall()
  conn.close()

  result = []
  for order_id, text, status, created_at, delivery_group in rows:
    workers = get_order_workers(order_id)
    comments = get_order_comments(order_id)
    result.append(
        (order_id, text, status, created_at, delivery_group, workers, comments)
    )
  return result


# --- КЛАВІАТУРИ ---
def get_manager_menu():
  return ReplyKeyboardMarkup(
      keyboard=[
          [KeyboardButton(text="➕ Нове замовлення")],
          [
              KeyboardButton(text="📊 Статистика складу"),
              KeyboardButton(text="📜 Усі замовлення за весь час"),
          ],
          [KeyboardButton(text="🔄 Змінити роль")],
      ],
      resize_keyboard=True,
  )


def get_order_entry_menu():
  return ReplyKeyboardMarkup(
      keyboard=[
          [KeyboardButton(text="⬅️ Назад до вибору групи")],
          [KeyboardButton(text="🏠 У головне меню")],
      ],
      resize_keyboard=True,
  )


def get_group_selection_keyboard():
  return InlineKeyboardMarkup(
      inline_keyboard=[
          [
              InlineKeyboardButton(
                  text="📮 Нова Пошта", callback_data="ordergroup_nova_poshta"
              )
          ],
          [
              InlineKeyboardButton(
                  text="🚚 Відвантаження до клієнтів",
                  callback_data="ordergroup_clients",
              )
          ],
      ]
  )


def get_worker_menu():
  return ReplyKeyboardMarkup(
      keyboard=[
          [
              KeyboardButton(text="📋 Усі завдання"),
              KeyboardButton(text="📋 Мої активні замовлення"),
          ],
          [
              KeyboardButton(text="📄 ТТН"),
              KeyboardButton(text="🚚 Відвантажено"),
          ],
          [
              KeyboardButton(text="📜 Усі завдання складу"),
              KeyboardButton(text="🔄 Змінити роль"),
          ],
      ],
      resize_keyboard=True,
  )


def get_logist_menu():
  return ReplyKeyboardMarkup(
      keyboard=[
          [KeyboardButton(text="💬 Коментарі до замовлень")],
          [
              KeyboardButton(text="🟢 Зібрані замовлення"),
              KeyboardButton(text="📜 Усі замовлення за весь час"),
          ],
          [KeyboardButton(text="🔄 Змінити роль")],
      ],
      resize_keyboard=True,
  )


def get_order_action_keyboard(order_id: int, include_comment: bool = True):
  row1 = [
      InlineKeyboardButton(
          text="📥 Взяти в роботу", callback_data=f"take_{order_id}"
      ),
      InlineKeyboardButton(
          text="🟢 Зібране", callback_data=f"done_{order_id}"
      ),
  ]
  rows = [
      row1,
      [
          InlineKeyboardButton(
              text="🚚 Відвантажено", callback_data=f"ship_{order_id}"
          )
      ],
  ]
  if include_comment:
    rows.append([
        InlineKeyboardButton(
            text="💬 Коментар", callback_data=f"comment_{order_id}"
        )
    ])
  return InlineKeyboardMarkup(inline_keyboard=rows)


def build_order_card_text(order: dict, include_full_comments: bool = True) -> str:
  order_id = order["order_id"]
  group_label = format_group_label(order.get("delivery_group"))
  workers = get_order_workers(order_id)
  workers_str = (
      ", ".join([w[1] or "Працівник" for w in workers])
      if workers
      else "Ще ніхто не взяв"
  )
  comments = get_order_comments(order_id)
  comments_block = ""
  if comments and include_full_comments:
    comments_block = "\n\n💬 **Коментарі складу:**\n" + "\n".join(
        [
            f"• **{c[0] or 'Працівник'}** ({c[2]}): _{c[1]}_"
            for c in comments
        ]
    )

  ttn_block = ""
  if order.get("ttn_file_id"):
    ttn_name = order.get("ttn_file_name") or "ТТН"
    ttn_time = order.get("ttn_uploaded_at") or ""
    ttn_block = f"\n📄 **ТТН прикріплено:** `{ttn_name}` ({ttn_time})"

  return (
      f"📦 **Замовлення №{order_id}** ({group_label})\n"
      f"📌 Статус: *{order['status']}*\n"
      f"📅 Створено: {order['created_at']}\n"
      f"👷 Виконавці: **{workers_str}**{ttn_block}\n\n"
      f"**Завдання:**\n{order['text']}{comments_block}"
  )


# --- ДОПОМІЖНА ФУНКЦІЯ ДЛЯ ВІДКРИТТЯ ПОВНОЇ КАРТКИ ЗАМОВЛЕННЯ + ТТН ---
async def send_full_order_card(
    chat_id: int,
    order: dict,
    for_logist: bool = False,
    include_ttn_file: bool = True,
):
  order_id = order["order_id"]
  group_label = format_group_label(order.get("delivery_group"))
  msg_text = build_order_card_text(order, include_full_comments=True)

  if for_logist:
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="📄 Додати ТТН (PDF / Фото)",
                callback_data=f"attach_ttn_{order_id}",
            )
        ]]
    )
  else:
    if order["status"] == "Відвантажено":
      keyboard = InlineKeyboardMarkup(
          inline_keyboard=[[
              InlineKeyboardButton(
                  text="💬 Коментар", callback_data=f"comment_{order_id}"
              )
          ]]
      )
    else:
      keyboard = InlineKeyboardMarkup(
          inline_keyboard=[
              [
                  InlineKeyboardButton(
                      text="📥 Взяти в роботу", callback_data=f"take_{order_id}"
                  ),
                  InlineKeyboardButton(
                      text="🟢 Зібране", callback_data=f"done_{order_id}"
                  ),
              ],
              [
                  InlineKeyboardButton(
                      text="🚚 Відвантажено", callback_data=f"ship_{order_id}"
                  ),
                  InlineKeyboardButton(
                      text="💬 Коментар", callback_data=f"comment_{order_id}"
                  ),
              ],
          ]
      )

  if order.get("photo_id"):
    await bot.send_photo(
        chat_id,
        photo=order["photo_id"],
        caption=msg_text[:1024],
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    if len(msg_text) > 1024:
      await bot.send_message(
          chat_id,
          text=f"📦 **Продовження №{order_id}:**\n\n{msg_text[1024:]}",
          parse_mode="Markdown",
      )
  elif order.get("file_id"):
    await bot.send_document(
        chat_id,
        document=order["file_id"],
        caption=msg_text[:1024],
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    if len(msg_text) > 1024:
      await bot.send_message(
          chat_id,
          text=f"📦 **Продовження №{order_id}:**\n\n{msg_text[1024:]}",
          parse_mode="Markdown",
      )
  else:
    await bot.send_message(
        chat_id,
        text=msg_text,
        parse_mode="Markdown",
        reply_markup=keyboard,
    )

  if include_ttn_file and order.get("ttn_file_id") and not for_logist:
    ttn_name = order.get("ttn_file_name") or "ТТН"
    ship_btn = (
        InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="🚚 Відвантажено", callback_data=f"ship_{order_id}"
                )
            ]]
        )
        if order["status"] != "Відвантажено"
        else None
    )
    await send_ttn_attachment(
        chat_id,
        order,
        caption=(
            f"📄 **ТТН до завдання №{order_id}** ({group_label})\n"
            f"Файл: `{ttn_name}`"
        ),
        reply_markup=ship_btn,
    )


# --- СТАНИ ДЛЯ FSM ---
class OrderStates(StatesGroup):
  waiting_for_order_group = State()
  waiting_for_order_content = State()
  waiting_for_order_comment = State()
  waiting_for_ttn_pdf = State()


# --- СТАРТ ТА ВИБІР РОЛІ ---
@router.message(CommandStart())
@router.message(F.text == "🔄 Змінити роль")
async def cmd_start(message: Message, state: FSMContext):
  await state.clear()
  keyboard = InlineKeyboardMarkup(
      inline_keyboard=[
          [
              InlineKeyboardButton(
                  text="👨‍💼 Я — Менеджер", callback_data="role_manager"
              ),
              InlineKeyboardButton(
                  text="📦 Я — Складський працівник", callback_data="role_worker"
              ),
          ],
          [
              InlineKeyboardButton(
                  text="🚛 Я — Логіст", callback_data="role_logist"
              )
          ],
      ]
  )
  await message.answer(
      "Вітаю! Оберіть вашу роль у системі:", reply_markup=keyboard
  )


@router.callback_query(F.data.startswith("role_"))
async def set_role_callback(callback: CallbackQuery):
  user_id = callback.from_user.id
  full_name = callback.from_user.full_name
  role = callback.data.split("_")[1]
  set_user_role(user_id, full_name, role)

  await callback.message.delete()
  if role == "manager":
    await callback.message.answer(
        "✅ Ви зареєстровані як **Менеджер**.",
        parse_mode="Markdown",
        reply_markup=get_manager_menu(),
    )
  elif role == "logist":
    await callback.message.answer(
        "✅ Ви зареєстровані як **Логіст**.",
        parse_mode="Markdown",
        reply_markup=get_logist_menu(),
    )
  else:
    await callback.message.answer(
        "✅ Ви зареєстровані як **Складський працівник**.",
        parse_mode="Markdown",
        reply_markup=get_worker_menu(),
    )
  await callback.answer()


# --- ВКЛАДКА ЛОГІСТА: КОМЕНТАРІ ДО ЗАМОВЛЕНЬ (ПОВНЕ ЗАВДАННЯ + КОМЕНТАР + ТТН) ---
@router.message(F.text == "💬 Коментарі до замовлень")
async def show_logist_comments(message: Message):
  if get_user_role(message.from_user.id) != "logist":
    await message.answer("Ця функція доступна лише логістам.")
    return

  orders_with_comments = get_recent_comments_with_orders(limit=20)
  if not orders_with_comments:
    await message.answer("Поки що складські працівники не залишили коментарів.")
    return

  await message.answer(
      "💬 **Завдання з коментарями складу:**", parse_mode="Markdown"
  )
  for order in orders_with_comments:
    await send_full_order_card(message.from_user.id, order, for_logist=True)


# --- ПРИКРІПЛЕННЯ ТТН (PDF АБО ФОТО) ЛОГІСТОМ ---
@router.callback_query(F.data.startswith("attach_ttn_"))
async def prompt_attach_ttn(callback: CallbackQuery, state: FSMContext):
  if get_user_role(callback.from_user.id) != "logist":
    await callback.answer(
        "Тільки логісти можуть додавати ТТН до замовлень.", show_alert=True
    )
    return

  order_id = int(callback.data.replace("attach_ttn_", "", 1))
  order = get_order(order_id)
  if not order:
    await callback.answer("Замовлення не знайдено.", show_alert=True)
    return

  await state.update_data(ttn_order_id=order_id)
  await state.set_state(OrderStates.waiting_for_ttn_pdf)
  await callback.message.answer(
      f"📄 Надішліть **PDF-файл або фото ТТН** для замовлення"
      f" **№{order_id}**:",
      parse_mode="Markdown",
  )
  await callback.answer()


@router.message(OrderStates.waiting_for_ttn_pdf, F.document)
async def save_ttn_document(message: Message, state: FSMContext):
  doc = message.document
  file_name = doc.file_name or "TTN.pdf"
  is_pdf = (doc.mime_type == "application/pdf") or file_name.lower().endswith(
      ".pdf"
  )
  if not is_pdf:
    await message.answer(
        "⚠️ Надішліть **PDF-файл** (`.pdf`) або **фото** ТТН.",
        parse_mode="Markdown",
    )
    return

  data = await state.get_data()
  order_id = data.get("ttn_order_id")
  await state.clear()

  order = get_order(order_id)
  if not order:
    await message.answer(
        "Замовлення не знайдено.", reply_markup=get_logist_menu()
    )
    return

  attach_order_ttn(
      order_id, doc.file_id, file_name, ttn_file_type="document"
  )
  updated_order = get_order(order_id) or order
  group_label = format_group_label(order.get("delivery_group"))

  await message.answer(
      f"✅ ТТН (`{file_name}`) прикріплено до замовлення **№{order_id}**"
      f" ({group_label}) та надіслано складу!",
      parse_mode="Markdown",
      reply_markup=get_logist_menu(),
  )

  workers = get_all_workers()
  for worker_id in workers:
    try:
      await send_ttn_attachment(
          worker_id,
          updated_order,
          caption=(
              f"📄 **Нова ТТН до замовлення №{order_id}** ({group_label})\n"
              f"Файл: `{file_name}`\n\n{order['text']}"
          ),
      )
    except Exception:
      pass


@router.message(OrderStates.waiting_for_ttn_pdf, F.photo)
async def save_ttn_photo(message: Message, state: FSMContext):
  photo = message.photo[-1]
  file_name = "TTN_photo.jpg"

  data = await state.get_data()
  order_id = data.get("ttn_order_id")
  await state.clear()

  order = get_order(order_id)
  if not order:
    await message.answer(
        "Замовлення не знайдено.", reply_markup=get_logist_menu()
    )
    return

  attach_order_ttn(
      order_id, photo.file_id, file_name, ttn_file_type="photo"
  )
  updated_order = get_order(order_id) or order
  group_label = format_group_label(order.get("delivery_group"))

  await message.answer(
      f"✅ Фото ТТН прикріплено до замовлення **№{order_id}**"
      f" ({group_label}) та надіслано складу!",
      parse_mode="Markdown",
      reply_markup=get_logist_menu(),
  )

  workers = get_all_workers()
  for worker_id in workers:
    try:
      await send_ttn_attachment(
          worker_id,
          updated_order,
          caption=(
              f"📄 **Нова ТТН (фото) до замовлення №{order_id}**"
              f" ({group_label})\n\n{order['text']}"
          ),
      )
    except Exception:
      pass


@router.message(OrderStates.waiting_for_ttn_pdf)
async def invalid_ttn_input(message: Message):
  await message.answer(
      "⚠️ Очікується **PDF-файл** або **фото** ТТН. Надішліть документ `.pdf`"
      " чи зображення.",
      parse_mode="Markdown",
  )


# --- ВКЛАДКА ПРАЦІВНИКА: ТТН (ПОВНЕ ЗАВДАННЯ + ПРИКРІПЛЕНА ТТН) ---
@router.message(F.text == "📄 ТТН")
async def show_worker_ttns(message: Message):
  if get_user_role(message.from_user.id) != "worker":
    await message.answer("Ця функція доступна лише складським працівникам.")
    return

  orders_with_ttn = get_orders_with_ttn(limit=25)
  if not orders_with_ttn:
    await message.answer("Поки що немає завдань із прикріпленою ТТН.")
    return

  for order in orders_with_ttn:
    order_id = order["order_id"]
    group_label = format_group_label(order.get("delivery_group"))
    msg_text = build_order_card_text(order, include_full_comments=True)

    task_keyboard = (
        InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="🚚 Відвантажено", callback_data=f"ship_{order_id}"
                ),
                InlineKeyboardButton(
                    text="💬 Коментар", callback_data=f"comment_{order_id}"
                ),
            ]]
        )
        if order["status"] != "Відвантажено"
        else InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="💬 Коментар", callback_data=f"comment_{order_id}"
                )
            ]]
        )
    )

    if order.get("photo_id"):
      await bot.send_photo(
          message.from_user.id,
          photo=order["photo_id"],
          caption=msg_text[:1024],
          parse_mode="Markdown",
          reply_markup=task_keyboard,
      )
      if len(msg_text) > 1024:
        await bot.send_message(
            message.from_user.id,
            text=f"📦 **Продовження №{order_id}:**\n\n{msg_text[1024:]}",
            parse_mode="Markdown",
        )
    elif order.get("file_id"):
      await bot.send_document(
          message.from_user.id,
          document=order["file_id"],
          caption=msg_text[:1024],
          parse_mode="Markdown",
          reply_markup=task_keyboard,
      )
      if len(msg_text) > 1024:
        await bot.send_message(
            message.from_user.id,
            text=f"📦 **Продовження №{order_id}:**\n\n{msg_text[1024:]}",
            parse_mode="Markdown",
        )
    else:
      await bot.send_message(
          message.from_user.id,
          text=msg_text,
          parse_mode="Markdown",
          reply_markup=task_keyboard,
      )

    ttn_name = order.get("ttn_file_name") or "ТТН"
    ship_keyboard = (
        InlineKeyboardMarkup(
            inline_keyboard=[[
                InlineKeyboardButton(
                    text="🚚 Відвантажено", callback_data=f"ship_{order_id}"
                )
            ]]
        )
        if order["status"] != "Відвантажено"
        else None
    )
    await send_ttn_attachment(
        message.from_user.id,
        order,
        caption=(
            f"📎 **ТТН прикріплена до завдання №{order_id}**"
            f" ({group_label})\nФайл: `{ttn_name}`"
        ),
        reply_markup=ship_keyboard,
    )


# --- ОКРЕМА ВКЛАДКА ПРАЦІВНИКА: ВІДВАНТАЖЕНО (ЗАВДАННЯ + ТТН + КНОПКА ВІДВАНТАЖЕНО) ---
@router.message(F.text == "🚚 Відвантажено")
async def show_worker_shipments(message: Message):
  if get_user_role(message.from_user.id) != "worker":
    await message.answer("Ця функція доступна лише складським працівникам.")
    return

  tasks = get_all_warehouse_tasks(limit=25)
  if not tasks:
    await message.answer("На складі поки що немає завдань.")
    return

  for order in tasks:
    await send_full_order_card(
        message.from_user.id,
        order,
        for_logist=False,
        include_ttn_file=True,
    )


# --- ЗАГАЛЬНА КНОПКА ПРАЦІВНИКА: УСІ ЗАВДАННЯ ---
@router.message(F.text == "📋 Усі завдання")
async def show_all_worker_tasks(message: Message):
  if get_user_role(message.from_user.id) != "worker":
    await message.answer("Ця функція доступна лише складським працівникам.")
    return

  tasks = get_all_warehouse_tasks(limit=25)
  if not tasks:
    await message.answer("На складі поки що немає завдань.")
    return

  for order in tasks:
    await send_full_order_card(
        message.from_user.id,
        order,
        for_logist=False,
        include_ttn_file=True,
    )


# --- ВКЛАДКА ЛОГІСТА: ЗІБРАНІ ЗАМОВЛЕННЯ ---
@router.message(F.text == "🟢 Зібрані замовлення")
async def show_logist_done_orders(message: Message):
  if get_user_role(message.from_user.id) != "logist":
    await message.answer("Ця функція доступна лише логістам.")
    return

  orders = get_filtered_orders("done")
  if not orders:
    await message.answer("Поки що немає зібраних замовлень.")
    return

  text = "🟢 **Зібрані замовлення (готові до відвантаження):**\n\n"
  for (
      order_id,
      order_text,
      status,
      created_at,
      delivery_group,
      workers,
      comments,
  ) in orders:
    group_label = format_group_label(delivery_group)
    short_text = (
        order_text[:35] + "..." if len(order_text) > 35 else order_text
    )
    workers_str = (
        ", ".join([w[1] or "Працівник" for w in workers])
        if workers
        else "Не вказано"
    )
    text += f"🆔 **№{order_id}** | {group_label} | *{status}*\n"
    text += f"📅 Створено: {created_at} | 👷 Зібрали: {workers_str}\n"
    text += f"📝 {short_text}\n"
    if comments:
      for c_name, c_text, c_time in comments:
        text += f"   💬 {c_name or 'Працівник'}: _{c_text}_ ({c_time})\n"
    else:
      text += "   💬 Коментарів немає\n"
    text += "-----------------------------------\n"

  if len(text) > 4000:
    text = text[:4000] + "\n\n*(Список занадто довгий, показано останні записи)*"

  await message.answer(text, parse_mode="Markdown")


# --- СТВОРЕННЯ ЗАМОВЛЕННЯ МЕНЕДЖЕРОМ (КРОК 1: ВИБІР ГРУПИ) ---
@router.message(F.text == "➕ Нове замовлення")
async def start_order(message: Message, state: FSMContext):
  if get_user_role(message.from_user.id) != "manager":
    await message.answer("Ця функція доступна лише менеджерам.")
    return

  await message.answer(
      "Оберіть групу відправлення для нового замовлення:",
      reply_markup=get_group_selection_keyboard(),
  )
  await state.set_state(OrderStates.waiting_for_order_group)


@router.callback_query(
    OrderStates.waiting_for_order_group, F.data.startswith("ordergroup_")
)
async def select_order_group(callback: CallbackQuery, state: FSMContext):
  group_code = callback.data.replace("ordergroup_", "", 1)
  group_label = format_group_label(group_code)

  await state.update_data(delivery_group=group_code)
  await state.set_state(OrderStates.waiting_for_order_content)

  await callback.message.edit_text(
      f"Обрано групу: **{group_label}**\n\n"
      "Надсилайте замовлення одне за одним (текст, фото або файл).\n"
      "Ви залишитеся в цій групі, доки не натиснете **«⬅️ Назад до вибору"
      " групи»** або **«🏠 У головне меню»**.",
      parse_mode="Markdown",
  )
  await callback.message.answer(
      f"Режим додавання: **{group_label}**",
      parse_mode="Markdown",
      reply_markup=get_order_entry_menu(),
  )
  await callback.answer()


# --- КНОПКА «НАЗАД ДО ВИБОРУ ГРУПИ» ---
@router.message(F.text == "⬅️ Назад до вибору групи")
async def back_to_group_selection(message: Message, state: FSMContext):
  if get_user_role(message.from_user.id) != "manager":
    await message.answer(
        "Ця функція доступна лише менеджерам.",
        reply_markup=get_manager_menu(),
    )
    return

  await state.set_state(OrderStates.waiting_for_order_group)
  await message.answer(
      "Оберіть групу відправлення:",
      reply_markup=get_group_selection_keyboard(),
  )


# --- КНОПКА «У ГОЛОВНЕ МЕНЮ» ---
@router.message(F.text == "🏠 У головне меню")
async def back_to_main_menu(message: Message, state: FSMContext):
  await state.clear()
  role = get_user_role(message.from_user.id)
  if role == "manager":
    await message.answer("Головне меню менеджера.", reply_markup=get_manager_menu())
  elif role == "logist":
    await message.answer("Головне меню логіста.", reply_markup=get_logist_menu())
  elif role == "worker":
    await message.answer(
        "Головне меню складського працівника.", reply_markup=get_worker_menu()
    )
  else:
    await cmd_start(message, state)


# --- СТВОРЕННЯ ЗАМОВЛЕННЯ МЕНЕДЖЕРОМ (КРОК 2: КОНТЕНТ ЗАМОВЛЕННЯ) ---
@router.message(OrderStates.waiting_for_order_content, F.photo | F.document | F.text)
async def process_order_content(message: Message, state: FSMContext):
  data = await state.get_data()
  delivery_group = data.get("delivery_group", "nova_poshta")
  group_label = format_group_label(delivery_group)

  text = (
      message.caption
      if message.caption
      else (message.text if message.text else "Без опису")
  )

  photo_id = None
  file_id = None
  file_type = None

  if message.photo:
    photo_id = message.photo[-1].file_id
    file_type = "photo"
  elif message.document:
    file_id = message.document.file_id
    file_type = "document"

  order_id = create_order(
      text, message.from_user.id, delivery_group, photo_id, file_id, file_type
  )

  back_inline = InlineKeyboardMarkup(
      inline_keyboard=[[
          InlineKeyboardButton(
              text="⬅️ Назад до вибору групи",
              callback_data="back_to_group_select",
          )
      ]]
  )
  await message.answer(
      f"✅ Замовлення **№{order_id}** ({group_label}) створено та відправлено на"
      " склад!\n"
      f"Продовжуйте надсилати наступні замовлення в **{group_label}** або"
      " натисніть **«⬅️ Назад до вибору групи»**.",
      parse_mode="Markdown",
      reply_markup=back_inline,
  )

  keyboard = get_order_action_keyboard(order_id)
  workers = get_all_workers()
  for worker_id in workers:
    try:
      caption_text = (
          f"📦 **Нове замовлення №{order_id}**\n"
          f"🏷 Група: **{group_label}**\n\n{text}"
      )
      if photo_id:
        await bot.send_photo(
            worker_id,
            photo=photo_id,
            caption=caption_text[:1024],
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
      elif file_id:
        await bot.send_document(
            worker_id,
            document=file_id,
            caption=caption_text[:1024],
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
      else:
        await bot.send_message(
            worker_id,
            text=caption_text,
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
    except Exception:
      pass


@router.callback_query(F.data == "back_to_group_select")
async def callback_back_to_group_select(
    callback: CallbackQuery, state: FSMContext
):
  if get_user_role(callback.from_user.id) != "manager":
    await callback.answer("Ця функція доступна лише менеджерам.", show_alert=True)
    return

  await state.set_state(OrderStates.waiting_for_order_group)
  await callback.message.answer(
      "Оберіть групу відправлення:",
      reply_markup=get_group_selection_keyboard(),
  )
  await callback.answer()


# --- СТАТИСТИКА СКЛАДУ У ВІДСОТКАХ ---
@router.message(F.text == "📊 Статистика складу")
async def show_statistics(message: Message):
  if get_user_role(message.from_user.id) != "manager":
    await message.answer("Ця функція доступна лише менеджерам.")
    return

  total_orders_done, stats = get_warehouse_stats()
  if not stats:
    await message.answer("Поки що немає даних про працівників та замовлення.")
    return

  text = (
      "📊 **Статистика збирання замовлень:**\n"
      f"📦 Усього закрито замовлень на складі: `{total_orders_done}`\n\n"
  )
  for worker_name, done_count, pct in stats:
    bar_filled = round(pct / 10)
    bar = "🟩" * bar_filled + "⬜" * (10 - bar_filled)
    text += (
        f"👤 **{worker_name}**\n"
        f"   Зібрано: `{done_count}` шт. — **{pct:.1f}%**\n"
        f"   {bar}\n\n"
    )

  await message.answer(text, parse_mode="Markdown")


# --- ВИБІР ФІЛЬТРУ ІСТОРІЇ (СТАТУСИ + ГРУПИ) ---
@router.message(
    F.text.in_({"📜 Усі замовлення за весь час", "📜 Усі завдання складу"})
)
async def choose_order_filter(message: Message):
  role = get_user_role(message.from_user.id)
  if role not in ["manager", "worker", "logist"]:
    await message.answer("Будь ласка, оберіть вашу роль через /start.")
    return

  keyboard = InlineKeyboardMarkup(
      inline_keyboard=[
          [
              InlineKeyboardButton(
                  text="🟡 Активні", callback_data="history_active"
              ),
              InlineKeyboardButton(
                  text="🟢 Виконані", callback_data="history_done"
              ),
          ],
          [
              InlineKeyboardButton(
                  text="📮 Нова Пошта", callback_data="history_np"
              ),
              InlineKeyboardButton(
                  text="🚚 До клієнтів", callback_data="history_clients"
              ),
          ],
          [
              InlineKeyboardButton(
                  text="📚 Усі замовлення", callback_data="history_all"
              )
          ],
      ]
  )
  await message.answer(
      "Оберіть категорію або групу замовлень для перегляду:",
      reply_markup=keyboard,
  )


# --- ОБРОБКА НАТИСКАННЯ ФІЛЬТРІВ ІСТОРІЇ ---
@router.callback_query(F.data.startswith("history_"))
async def show_filtered_history(callback: CallbackQuery):
  role = get_user_role(callback.from_user.id)
  if role not in ["manager", "worker", "logist"]:
    await callback.answer("Дія недоступна.", show_alert=True)
    return

  filter_type = callback.data.split("_")[1]
  orders = get_filtered_orders(filter_type)

  if not orders:
    await callback.message.edit_text(
        "📭 За таким фільтром замовлень не знайдено."
    )
    await callback.answer()
    return

  titles = {
      "active": "🟡 Активні замовлення:",
      "done": "🟢 Виконані замовлення:",
      "np": "📮 Група: Нова Пошта:",
      "clients": "🚚 Група: Відвантаження до клієнтів:",
      "all": "📚 Усі замовлення за весь час:",
  }

  text = f"📜 **{titles.get(filter_type, 'Історія')}**\n\n"
  inline_buttons = []

  for (
      order_id,
      order_text,
      status,
      created_at,
      delivery_group,
      workers,
      comments,
  ) in orders:
    group_label = format_group_label(delivery_group)
    short_text = (
        order_text[:35] + "..." if len(order_text) > 35 else order_text
    )
    workers_str = (
        ", ".join([w[1] or "Працівник" for w in workers])
        if workers
        else "Ще ніхто не взяв"
    )
    text += f"🆔 **№{order_id}** | {group_label}\n"
    text += f"📌 Статус: *{status}* | 📅 {created_at}\n"
    text += f"👷 Виконавці: {workers_str}\n"
    text += f"📝 {short_text}\n"

    if comments:
      for c_name, c_text, c_time in comments:
        text += f"   💬 {c_name or 'Працівник'}: _{c_text}_ ({c_time})\n"

    text += "-----------------------------------\n"

    if role == "worker":
      row_btns = [
          InlineKeyboardButton(
              text=f"💬 Коментар №{order_id}", callback_data=f"comment_{order_id}"
          )
      ]
      if status != "Відвантажено":
        if status != "Зібране":
          row_btns.insert(
              0,
              InlineKeyboardButton(
                  text=f"📥 Взяти №{order_id}", callback_data=f"take_{order_id}"
              ),
          )
          row_btns.append(
              InlineKeyboardButton(
                  text=f"🟢 Зібране №{order_id}", callback_data=f"done_{order_id}"
              )
          )
        row_btns.append(
            InlineKeyboardButton(
                text=f"🚚 Відвантажено №{order_id}",
                callback_data=f"ship_{order_id}",
            )
        )
      inline_buttons.append(row_btns)
    elif role == "logist":
      inline_buttons.append([
          InlineKeyboardButton(
              text=f"📄 ТТН №{order_id}", callback_data=f"attach_ttn_{order_id}"
          )
      ])

  keyboard = (
      InlineKeyboardMarkup(inline_keyboard=inline_buttons)
      if inline_buttons
      else None
  )

  if len(text) > 4000:
    text = text[:4000] + "\n\n*(Список занадто довгий, показано частину)*"

  await callback.message.edit_text(
      text, parse_mode="Markdown", reply_markup=keyboard
  )
  await callback.answer()


# --- ПЕРЕГЛЯД АКТИВНИХ ЗАМОВЛЕНЬ ПРАЦІВНИКА ---
@router.message(F.text == "📋 Мої активні замовлення")
async def show_active_orders(message: Message):
  if get_user_role(message.from_user.id) != "worker":
    await message.answer("Ця функція доступна лише складським працівникам.")
    return

  active_orders = get_worker_active_orders(message.from_user.id)
  if not active_orders:
    await message.answer("У вас зараз немає активних замовлень у роботі.")
    return

  for order_id, _, _, _, _, _, _ in active_orders:
    order = get_order(order_id)
    if order:
      await send_full_order_card(
          message.from_user.id,
          order,
          for_logist=False,
          include_ttn_file=True,
      )


# --- ДОДАВАННЯ КОМЕНТАРЯ ДО ЗАМОВЛЕННЯ ---
@router.callback_query(F.data.startswith("comment_"))
async def prompt_order_comment(callback: CallbackQuery, state: FSMContext):
  if get_user_role(callback.from_user.id) != "worker":
    await callback.answer(
        "Тільки складські працівники можуть залишати коментарі до замовлень!",
        show_alert=True,
    )
    return

  order_id = int(callback.data.split("_")[1])
  order = get_order(order_id)
  if not order:
    await callback.answer("Замовлення не знайдено.", show_alert=True)
    return

  await state.update_data(comment_order_id=order_id)
  await state.set_state(OrderStates.waiting_for_order_comment)
  await callback.message.answer(
      f"💬 Введіть коментар до замовлення **№{order_id}** (наприклад, кількість"
      " палет або розмір посилки):",
      parse_mode="Markdown",
  )
  await callback.answer()


@router.message(OrderStates.waiting_for_order_comment)
async def save_order_comment_handler(message: Message, state: FSMContext):
  comment_text = (message.text or "").strip()
  if not comment_text:
    await message.answer("Коментар не може бути порожнім. Введіть текст:")
    return

  data = await state.get_data()
  order_id = data.get("comment_order_id")
  await state.clear()

  order = get_order(order_id)
  if not order:
    await message.answer(
        "Замовлення не знайдено.", reply_markup=get_worker_menu()
    )
    return

  worker_name = message.from_user.full_name
  group_label = format_group_label(order.get("delivery_group"))
  add_order_comment(order_id, message.from_user.id, comment_text)

  await message.answer(
      f"✅ Коментар до замовлення **№{order_id}** ({group_label})"
      f" збережено:\n_{comment_text}_",
      parse_mode="Markdown",
      reply_markup=get_worker_menu(),
  )

  await notify_order_creator(
      order,
      f"💬 Працівник **{worker_name}** залишив коментар до вашого замовлення"
      f" **№{order_id}** ({group_label}):\n_{comment_text}_",
  )

  await notify_logisticians(
      f"🚛💬 Новий коментар від **{worker_name}** до замовлення"
      f" **№{order_id}** ({group_label}):\n_{comment_text}_"
  )


# --- ВЗЯТТЯ ЗАМОВЛЕННЯ В РОБОТУ (З ОДРАЗУ ВІДКРИТТЯМ ЗАВДАННЯ) ---
@router.callback_query(F.data.startswith("take_"))
async def take_order(callback: CallbackQuery):
  if get_user_role(callback.from_user.id) != "worker":
    await callback.answer(
        "Тільки складські працівники можуть брати замовлення!", show_alert=True
    )
    return

  order_id = int(callback.data.split("_")[1])
  order = get_order(order_id)
  if not order:
    await callback.answer("Замовлення не знайдено.", show_alert=True)
    return

  if order["status"] == "Відвантажено":
    await callback.answer(
        "Це замовлення вже відвантажено та закрито.", show_alert=True
    )
    return

  if order["status"] == "Зібране":
    await callback.answer("Це замовлення вже зібране.", show_alert=True)
    return

  join_order_work(order_id, callback.from_user.id)
  updated_order = get_order(order_id) or order
  group_label = format_group_label(updated_order.get("delivery_group"))

  worker_name = callback.from_user.full_name
  workers = get_order_workers(order_id)
  workers_str = ", ".join([w[1] or "Працівник" for w in workers])

  updated_body = (
      f"📦 **Замовлення №{order_id}** ({group_label})\n"
      f"📌 Статус: _Збирається_\n"
      f"👷 Виконавці: **{workers_str}**\n\n{updated_order['text']}"
  )
  keyboard = get_order_action_keyboard(order_id)

  opened_via_edit = False
  try:
    if callback.message.photo or callback.message.document:
      await callback.message.edit_caption(
          caption=updated_body[:1024],
          parse_mode="Markdown",
          reply_markup=keyboard,
      )
      opened_via_edit = True
    elif callback.message.text and callback.message.text.startswith(
        f"📦 **Нове замовлення №{order_id}**"
    ):
      await callback.message.edit_text(
          text=updated_body, parse_mode="Markdown", reply_markup=keyboard
      )
      opened_via_edit = True
  except Exception:
    pass

  if not opened_via_edit:
    await send_full_order_card(
        callback.from_user.id,
        updated_order,
        for_logist=False,
        include_ttn_file=True,
    )

  await notify_order_creator(
      updated_order,
      f"ℹ️ До збирання вашого замовлення **№{order_id}** ({group_label})"
      f" приєднався працівник **{worker_name}** (разом: {workers_str}).",
  )

  await callback.answer(f"Замовлення №{order_id} відкрито!")


# --- ПОЗНАЧЕННЯ ЗАМОВЛЕННЯ ЯК ЗІБРАНЕ ---
@router.callback_query(F.data.startswith("done_"))
async def mark_order_done(callback: CallbackQuery):
  if get_user_role(callback.from_user.id) != "worker":
    await callback.answer(
        "Тільки складські працівники можуть позначати замовлення зібраними!",
        show_alert=True,
    )
    return

  order_id = int(callback.data.split("_")[1])
  order = get_order(order_id)
  if not order:
    await callback.answer("Замовлення не знайдено.", show_alert=True)
    return

  if order["status"] == "Відвантажено":
    await callback.answer(
        "Це замовлення вже відвантажено та закрито.", show_alert=True
    )
    return

  if order["status"] == "Зібране":
    await callback.answer("Це замовлення вже позначене як зібране.", show_alert=True)
    return

  group_label = format_group_label(order.get("delivery_group"))
  worker_name = callback.from_user.full_name
  mark_order_done_by_worker(order_id, callback.from_user.id)
  workers = get_order_workers(order_id)
  workers_str = ", ".join([w[1] or "Працівник" for w in workers])

  done_text = (
      f"✅ **Замовлення №{order_id}** ({group_label}) — ЗІБРАНЕ\n"
      f"👷 Виконавці: **{workers_str}**\n\n{order['text']}"
  )
  done_keyboard = InlineKeyboardMarkup(
      inline_keyboard=[
          [
              InlineKeyboardButton(
                  text="🚚 Відвантажено", callback_data=f"ship_{order_id}"
              )
          ],
          [
              InlineKeyboardButton(
                  text="💬 Коментар", callback_data=f"comment_{order_id}"
              )
          ],
      ]
  )

  try:
    if callback.message.photo or callback.message.document:
      await callback.message.edit_caption(
          caption=done_text[:1024],
          parse_mode="Markdown",
          reply_markup=done_keyboard,
      )
    elif callback.message.text and (
        callback.message.text.startswith(f"📦 **Замовлення №{order_id}**")
        or callback.message.text.startswith(f"📦 **Нове замовлення №{order_id}**")
    ):
      await callback.message.edit_text(
          text=done_text, parse_mode="Markdown", reply_markup=done_keyboard
      )
  except Exception:
    pass

  await notify_order_creator(
      order,
      f"🟢 Ваше замовлення **№{order_id}** ({group_label}) позначив як"
      f" **ЗІБРАНЕ** працівник **{worker_name}** (виконавці: {workers_str}).",
  )

  await callback.answer("Замовлення позначено як зібране!")


# --- ФІНАЛЬНЕ ЗАКРИТТЯ ЗАМОВЛЕННЯ: ВІДВАНТАЖЕНО ---
@router.callback_query(F.data.startswith("ship_"))
async def mark_order_shipped_handler(callback: CallbackQuery):
  if get_user_role(callback.from_user.id) != "worker":
    await callback.answer(
        "Тільки складські працівники можуть позначати замовлення"
        " відвантаженими.",
        show_alert=True,
    )
    return

  order_id = int(callback.data.split("_")[1])
  order = get_order(order_id)
  if not order:
    await callback.answer("Замовлення не знайдено.", show_alert=True)
    return

  if order["status"] == "Відвантажено":
    await callback.answer(
        "Це замовлення вже відвантажено та закрите.", show_alert=True
    )
    return

  group_label = format_group_label(order.get("delivery_group"))
  worker_name = callback.from_user.full_name
  mark_order_shipped(order_id, callback.from_user.id)
  workers = get_order_workers(order_id)
  workers_str = ", ".join([w[1] or "Працівник" for w in workers])

  shipped_text = (
      f"🚚 **Замовлення №{order_id}** ({group_label}) — ВІДВАНТАЖЕНО"
      " (ЗАКРИТЕ)\n"
      f"👷 Виконавці: **{workers_str}**\n\n{order['text']}"
  )
  shipped_keyboard = InlineKeyboardMarkup(
      inline_keyboard=[[
          InlineKeyboardButton(
              text="💬 Коментар", callback_data=f"comment_{order_id}"
          )
      ]]
  )

  try:
    if callback.message.photo or callback.message.document:
      await callback.message.edit_caption(
          caption=shipped_text[:1024],
          parse_mode="Markdown",
          reply_markup=shipped_keyboard,
      )
    elif callback.message.text:
      await callback.message.edit_text(
          text=shipped_text,
          parse_mode="Markdown",
          reply_markup=shipped_keyboard,
      )
  except Exception:
    pass

  await notify_order_creator(
      order,
      f"🚚 Замовлення **№{order_id}** ({group_label}) офіційно **ВІДВАНТАЖЕНО**"
      f" та **ЗАКРИТЕ** (виконавець: **{worker_name}**).",
  )

  await callback.answer("Замовлення відвантажено та офіційно закрите!")


async def main():
  init_db()
  dp.include_router(router)
  await bot.delete_webhook(drop_pending_updates=True)
  await dp.start_polling(bot)


if __name__ == "__main__":
  asyncio.run(main())