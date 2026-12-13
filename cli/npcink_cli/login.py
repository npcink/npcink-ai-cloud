from __future__ import annotations

import getpass
import sys
import warnings
from collections.abc import Mapping
from urllib.parse import urlsplit

from .config import DEFAULT_BASE_URL, is_loopback_host
from .credentials import TOKEN_ENV, save_keychain_token, validate_token
from .errors import EXIT_AUTH, EXIT_OK, EXIT_RATE_LIMIT, EXIT_USAGE, CliError
from .http import ApiClient, Transport


def _read_token() -> str:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("请输入只读 Token（输入不显示）：")
    except (EOFError, getpass.GetPassWarning):
        raise CliError(
            EXIT_USAGE, "cli.terminal_required", "请在你自己的 Mac 终端运行 npcink login。"
        ) from None
    except KeyboardInterrupt:
        raise CliError(EXIT_USAGE, "cli.login_cancelled", "已取消登录。") from None


def login(*, base_url: str, transport: Transport, environ: Mapping[str, str]) -> int:
    if sys.platform != "darwin":
        raise CliError(EXIT_USAGE, "cli.login_requires_macos", "交互登录需要 macOS 钥匙串。")
    target = urlsplit(base_url)
    if target.scheme != "https" and not is_loopback_host(target.hostname):
        raise CliError(EXIT_USAGE, "cli.login_requires_https", "非本机 Cloud 地址需要 HTTPS。")
    label = f"M4 开发环境 · {base_url}" if base_url == DEFAULT_BASE_URL else base_url
    print(f"连接目标：{label}", file=sys.stderr)
    token = validate_token(_read_token())
    try:
        client = ApiClient(base_url, token, transport, timeout=10)
        client.get("/internal/service/admin/overview", {})
    except CliError as error:
        if error.exit_code == EXIT_AUTH:
            code = "cli.login_rejected"
            message = "令牌未通过验证。请检查是否已失效或属于另一个环境。"
        elif error.exit_code == EXIT_RATE_LIMIT:
            code, message = "cli.login_rate_limited", "请求过多，请稍后重试。"
        else:
            code = "cli.login_unreachable"
            message = "无法验证连接。请检查 Cloud 地址和 M4 预览连接。"
        raise CliError(error.exit_code, code, message) from None
    save_keychain_token(base_url, token)
    print("✓ 已连接。现在可以回到 AI 对话。")
    if environ.get(TOKEN_ENV):
        print(f"提示：已设置的 {TOKEN_ENV} 仍优先于钥匙串。", file=sys.stderr)
    return EXIT_OK
