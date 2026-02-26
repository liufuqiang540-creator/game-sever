import socket
import threading
import json
import os
import time
import logging
from colorama import init, Fore, Style

init(autoreset=True)

# ================= 配置 =================
HOST = "127.0.0.1"
PORT = 9000
USERS_FILE = "users.json"

# ================= 彩色日志格式 =================
class ColorFormatter(logging.Formatter):
    FORMATS = {
        logging.DEBUG:   Fore.CYAN    + "%(asctime)s [DEBUG]   %(message)s" + Style.RESET_ALL,
        logging.INFO:    Fore.GREEN   + "%(asctime)s [INFO]    %(message)s" + Style.RESET_ALL,
        logging.WARNING: Fore.YELLOW  + "%(asctime)s [WARNING] %(message)s" + Style.RESET_ALL,
        logging.ERROR:   Fore.RED     + "%(asctime)s [ERROR]   %(message)s" + Style.RESET_ALL,
    }

    def format(self, record):
        fmt = self.FORMATS.get(record.levelno, "%(message)s")
        formatter = logging.Formatter(fmt, datefmt="%Y-%m-%d %H:%M:%S")
        return formatter.format(record)

logger = logging.getLogger("ChatServer")
logger.setLevel(logging.DEBUG)

file_handler = logging.FileHandler("server.log", encoding="utf-8")
file_handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
))
logger.addHandler(file_handler)

console_handler = logging.StreamHandler()
console_handler.setFormatter(ColorFormatter())
logger.addHandler(console_handler)


# ================= 服务器类 =================
class ChatServer:

    def __init__(self):
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind((HOST, PORT))
        self.server.listen()

        self.lock = threading.Lock()
        self.users = self.load_users()
        self.online_users = {}   # conn -> 用户名
        self.rooms = {}          # 房间号 -> [conn]

        logger.info(f"服务器启动成功，监听地址 {HOST}:{PORT}")
        logger.info(f"已加载 {len(self.users)} 个注册用户")

    # ---------- 持久化 ----------
    @staticmethod
    def load_users():
        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_users(self):
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(self.users, f, ensure_ascii=False, indent=4)  # type: ignore

    # ---------- 消息广播 ----------
    def broadcast(self, room_id, message):
        """向指定房间内所有连接广播消息"""
        with self.lock:
            targets = list(self.rooms.get(room_id, []))
        for c in targets:
            try:
                c.send(message.encode())
            except Exception:
                pass

    def notify_others(self, room_id, message, exclude_conn):
        """向房间内除指定连接外的其他人发送通知"""
        with self.lock:
            targets = [c for c in self.rooms.get(room_id, []) if c != exclude_conn]
        for c in targets:
            try:
                c.send(message.encode())
            except Exception:
                pass

    # ---------- 用户管理 ----------
    def login(self, conn, username):
        with self.lock:
            is_new = username not in self.users
            if is_new:
                self.users[username] = {"room": None, "online": True}
                logger.info(f"新用户注册：{username}")
            else:
                self.users[username]["online"] = True
                logger.info(f"用户登录：{username}")
            self.online_users[conn] = username
            self.save_users()

        hint = "（新账号已创建）" if is_new else "（欢迎回来）"
        conn.send(f"[成功] 欢迎，{username} {hint}\n".encode())
        logger.debug(f"当前在线用户数：{len(self.online_users)}")

    def logout(self, conn):
        with self.lock:
            if conn in self.online_users:
                username = self.online_users[conn]
                self.users[username]["online"] = False
                self.users[username]["room"] = None
                del self.online_users[conn]
                self.save_users()
                logger.info(f"用户下线：{username}，当前在线：{len(self.online_users)} 人")

    # ---------- 内部：切换房间 ----------
    def _switch_room(self, conn, username, new_room_id):
        """将用户切换到新房间（需在 lock 外调用，内部会加锁）"""
        with self.lock:
            # 离开旧房间
            old_room = self.users[username].get("room")
            if old_room and old_room in self.rooms and conn in self.rooms[old_room]:
                self.rooms[old_room].remove(conn)
                if not self.rooms[old_room]:
                    del self.rooms[old_room]
                    logger.info(f"房间 #{old_room} 已无人，自动销毁")

            # 加入新房间
            if new_room_id not in self.rooms:
                self.rooms[new_room_id] = []
            if conn not in self.rooms[new_room_id]:
                self.rooms[new_room_id].append(conn)

            self.users[username]["room"] = new_room_id
            self.save_users()
            member_count = len(self.rooms[new_room_id])
            others = [c for c in self.rooms[new_room_id] if c != conn]

        return member_count, others

    # ---------- 房间管理 ----------
    def create_room(self, conn, room_id):
        """创建新房间，若已存在则提示"""
        username = self.online_users.get(conn)
        if not username:
            conn.send("[提示] 请先登录：/login <用户名>\n".encode())
            return
        with self.lock:
            if room_id in self.rooms:
                conn.send(f"[提示] 房间 #{room_id} 已存在，使用 /join {room_id} 加入\n".encode())
                return
            self.rooms[room_id] = []
            logger.info(f"用户 {username} 创建了新房间：#{room_id}")

        member_count, others = self._switch_room(conn, username, room_id)
        logger.info(f"用户 {username} 加入房间 #{room_id}，当前 {member_count} 人")
        conn.send(f"[成功] 房间 #{room_id} 创建成功，当前 {member_count} 人\n".encode())

    def join_room(self, conn, room_id):
        """加入指定房间，不存在则自动创建"""
        username = self.online_users.get(conn)
        if not username:
            conn.send("[提示] 请先登录：/login <用户名>\n".encode())
            return

        member_count, others = self._switch_room(conn, username, room_id)
        logger.info(f"用户 {username} 加入房间 #{room_id}，当前 {member_count} 人")
        conn.send(f"[成功] 已加入房间 #{room_id}，当前 {member_count} 人\n".encode())

        # 通知房间内其他人
        for c in others:
            try:
                c.send(f"[系统] {username} 加入了房间，当前 {member_count} 人\n".encode())
            except Exception:
                pass

    def match_room(self, conn):
        """自动匹配：优先加入人数最少的现有房间，否则新建"""
        username = self.online_users.get(conn)
        if not username:
            conn.send("[提示] 请先登录：/login <用户名>\n".encode())
            return

        with self.lock:
            current_room = self.users[username].get("room")
            # 寻找人数最少且不是当前所在房间的房间
            available = {r: c for r, c in self.rooms.items() if r != current_room}

        if available:
            target_room = min(available, key=lambda r: len(available[r]))
            logger.info(f"用户 {username} 自动匹配到房间 #{target_room}")
            conn.send(f"[提示] 为您匹配到房间 #{target_room}...\n".encode())
            self.join_room(conn, target_room)
        else:
            # 无可用房间，自动创建
            new_room_id = f"room{int(time.time()) % 10000}"
            logger.info(f"用户 {username} 自动匹配，创建新房间 #{new_room_id}")
            conn.send(f"[提示] 暂无可用房间，正在为您创建新房间...\n".encode())
            with self.lock:
                self.rooms[new_room_id] = []
            self.join_room(conn, new_room_id)

    def leave_room(self, conn):
        """用户断开时从房间移除"""
        username = self.online_users.get(conn, "未知用户")
        with self.lock:
            for room_id in list(self.rooms.keys()):
                if conn in self.rooms[room_id]:
                    self.rooms[room_id].remove(conn)
                    remaining = len(self.rooms[room_id])
                    others = list(self.rooms[room_id])
                    if not self.rooms[room_id]:
                        del self.rooms[room_id]
                        logger.info(f"房间 #{room_id} 已无人，自动销毁")
                    else:
                        for c in others:
                            try:
                                c.send(f"[系统] {username} 离开了房间，当前 {remaining} 人\n".encode())
                            except Exception:
                                pass

    # ---------- 状态展示 ----------
    def print_status(self):
        print(Fore.CYAN + f"{'─' * 50}" + Style.RESET_ALL)
        print(f"  在线：{len(self.online_users)} 人  |  注册总数：{len(self.users)} 人  |  活跃房间：{len(self.rooms)} 个")
        if self.online_users:
            print(f"  在线用户：{', '.join(self.online_users.values())}")
        if self.rooms:
            room_info = "  |  ".join([f"#{r}（{len(c)} 人）" for r, c in self.rooms.items()])
            print(f"  房间状态：{room_info}")
        print(Fore.CYAN + f"{'─' * 50}" + Style.RESET_ALL)

    # ---------- 客户端处理 ----------
    def handle_client(self, conn, addr):
        logger.info(f"新连接：{addr[0]}:{addr[1]}")
        try:
            while True:
                data = conn.recv(1024).decode().strip()
                if not data:
                    break

                username = self.online_users.get(conn, addr[0])
                logger.debug(f"收到数据 [{username}] -> {data}")

                if data.startswith("/login"):
                    parts = data.split(maxsplit=1)
                    if len(parts) < 2:
                        conn.send("[提示] 用法：/login <用户名>\n".encode())
                        continue
                    self.login(conn, parts[1])

                elif data.startswith("/create"):
                    parts = data.split(maxsplit=1)
                    if len(parts) < 2:
                        conn.send("[提示] 用法：/create <房间号>\n".encode())
                        continue
                    self.create_room(conn, parts[1])

                elif data.startswith("/join"):
                    parts = data.split(maxsplit=1)
                    if len(parts) < 2:
                        conn.send("[提示] 用法：/join <房间号>\n".encode())
                        continue
                    self.join_room(conn, parts[1])

                elif data.startswith("/match"):
                    self.match_room(conn)

                elif data.startswith("/rooms"):
                    with self.lock:
                        if self.rooms:
                            lines = ["[房间列表]"]
                            for r, c in self.rooms.items():
                                lines.append(f"  #{r}  {len(c)} 人")
                            msg = "\n".join(lines)
                        else:
                            msg = "[提示] 当前没有活跃的房间"
                    conn.send((msg + "\n").encode())

                elif data.startswith("/users"):
                    with self.lock:
                        lines = ["[用户列表]"]
                        for u, info in self.users.items():
                            status = "在线" if info["online"] else "离线"
                            room = f"  房间#{info['room']}" if info["room"] else ""
                            lines.append(f"  {u}  {status}{room}")
                        msg = "\n".join(lines)
                    conn.send((msg + "\n").encode())

                elif data.startswith("/exit"):
                    conn.send("[成功] 已断开连接，再见！\n".encode())
                    break

                elif data.startswith("/"):
                    conn.send(f"[提示] 未知命令：{data}，输入 /help 查看帮助\n".encode())

                else:
                    # ========== 普通消息：广播到房间 ==========
                    cur_username = self.online_users.get(conn)
                    if not cur_username:
                        conn.send("[提示] 请先登录：/login <用户名>\n".encode())
                        continue

                    with self.lock:
                        current_room = self.users[cur_username].get("room")

                    if not current_room:
                        conn.send("[提示] 请先加入房间再发送消息\n".encode())
                        continue

                    broadcast_msg = f"[#{current_room}] {cur_username}：{data}\n"
                    logger.info(f"房间 #{current_room} - {cur_username}：{data}")
                    self.broadcast(current_room, broadcast_msg)
                    continue  # 聊天消息不打印状态

                self.print_status()

        except Exception as e:
            logger.error(f"处理客户端 {addr} 时发生异常：{e}")

        finally:
            self.leave_room(conn)
            self.logout(conn)
            conn.close()
            logger.info(f"连接断开：{addr[0]}:{addr[1]}")

    # ---------- 主循环 ----------
    def start(self):
        logger.info("等待客户端连接...")
        try:
            while True:
                conn, addr = self.server.accept()
                threading.Thread(
                    target=self.handle_client,
                    args=(conn, addr),
                    daemon=True
                ).start()
        except KeyboardInterrupt:
            logger.warning("收到中断信号，服务器正在关闭...")
            self.server.close()


if __name__ == "__main__":
    ChatServer().start()
