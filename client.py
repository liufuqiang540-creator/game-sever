import socket
import threading
from colorama import init, Fore, Style

init(autoreset=True)

# ================= 配置 =================
HOST = "127.0.0.1"
PORT = 9000

# ================= 命令说明 =================
COMMANDS = [
    ("/login <用户名>",  "登录（未注册自动创建账号）"),
    ("/create <房间号>", "创建并加入新房间"),
    ("/join   <房间号>", "加入指定房间"),
    ("/match",           "自动匹配并加入房间"),
    ("/rooms",           "查看所有活跃房间"),
    ("/users",           "查看所有用户及状态"),
    ("/help",            "显示帮助信息"),
    ("/exit",            "断开连接并退出"),
    ("<消息内容>",       "在当前房间内发送消息"),
]


def print_help():
    print(Fore.CYAN + "\n可用命令：" + Style.RESET_ALL)
    print(Fore.CYAN + "─" * 52 + Style.RESET_ALL)
    for cmd, desc in COMMANDS:
        print(f"  {Fore.YELLOW}{cmd:<20}{Style.RESET_ALL}  {desc}")
    print(Fore.CYAN + "─" * 52 + Style.RESET_ALL + "\n")


def format_server_msg(msg: str) -> str:
    """根据消息前缀和内容添加颜色"""
    msg = msg.strip()
    if not msg:
        return ""
    lines = msg.splitlines()
    result = []
    for line in lines:
        if line.startswith("[成功]"):
            result.append(Fore.GREEN + line + Style.RESET_ALL)
        elif line.startswith("[提示]"):
            result.append(Fore.YELLOW + line + Style.RESET_ALL)
        elif line.startswith("[错误]"):
            result.append(Fore.RED + line + Style.RESET_ALL)
        elif line.startswith("[系统]"):
            # 系统通知（加入/离开房间）用青色
            result.append(Fore.CYAN + line + Style.RESET_ALL)
        elif line.startswith("[#") and "：" in line:
            # 聊天消息：[#房间号] 用户名：内容
            # 提取用户名部分加色
            try:
                prefix_end = line.index("]") + 1
                prefix = line[:prefix_end]          # [#room1]
                rest = line[prefix_end:].strip()    # 用户名：内容
                name_end = rest.index("：")
                name = rest[:name_end]
                content = rest[name_end:]
                result.append(
                    Fore.CYAN + prefix + " " + Style.RESET_ALL +
                    Fore.YELLOW + name + Style.RESET_ALL +
                    Fore.WHITE + content + Style.RESET_ALL
                )
            except Exception:
                result.append(Fore.WHITE + line + Style.RESET_ALL)
        elif line.startswith("[房间列表]") or line.startswith("[用户列表]"):
            result.append(Fore.CYAN + Style.BRIGHT + line + Style.RESET_ALL)
        else:
            result.append(Fore.WHITE + line + Style.RESET_ALL)
    return "\n".join(result)


def receive(sock):
    """后台线程：持续接收服务器消息"""
    while True:
        try:
            msg = sock.recv(1024).decode()
            if not msg:
                break
            formatted = format_server_msg(msg)
            if formatted:
                print(f"\r{formatted}")
                print(f"{Fore.CYAN}>>{Style.RESET_ALL} ", end="", flush=True)
        except Exception:
            break


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((HOST, PORT))
    except ConnectionRefusedError:
        print(Fore.RED + f"[错误] 无法连接到服务器 {HOST}:{PORT}，请确认服务器是否已启动" + Style.RESET_ALL)
        return

    print(Fore.GREEN + f"[成功] 已连接到服务器 {HOST}:{PORT}" + Style.RESET_ALL)
    print_help()

    # 启动后台接收线程
    threading.Thread(target=receive, args=(sock,), daemon=True).start()

    try:
        while True:
            try:
                print(f"{Fore.CYAN}>>{Style.RESET_ALL} ", end="", flush=True)
                msg = input()
            except EOFError:
                break

            if not msg.strip():
                continue

            # /help 本地处理
            if msg.strip() == "/help":
                print_help()
                continue

            sock.send(msg.encode())

            if msg.strip() == "/exit":
                break

    except KeyboardInterrupt:
        print(Fore.YELLOW + "\n[提示] 正在断开连接..." + Style.RESET_ALL)
        try:
            sock.send("/exit".encode())
        except Exception:
            pass

    sock.close()
    print(Fore.GREEN + "[成功] 连接已关闭，再见！" + Style.RESET_ALL)


if __name__ == "__main__":
    main()
