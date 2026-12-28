import base64
import hashlib
import os

from utils.os_flags import IS_MAC, IS_WINDOWS

if IS_WINDOWS:
    import win32crypt
elif IS_MAC:
    import Security

_LINUX_ENC_PREFIX = "LNX1:"
_KEY_FILE = os.path.expanduser("~/.aalc_secret_key")
_KEYCHAIN_PREFIX = "keychain:"
_KEYCHAIN_SERVICE = "AhabAssistantLimbusCompany"


def _get_linux_key() -> bytes:
    """以 0600 权限创建持久密钥；已有配置继续使用原密钥。"""
    try:
        fd = os.open(_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        with open(_KEY_FILE, "rb") as file:
            key = file.read().strip()
        if not key:
            raise ValueError("Linux 本地密钥文件为空") from None
        return key
    key = base64.b64encode(os.urandom(32))
    with os.fdopen(fd, "wb") as file:
        file.write(key)
    return key


def _xor_stream(data: bytes, key: bytes) -> bytes:
    """仅用于读取旧版 LNX1 配置，新增密文使用 AES-GCM。"""
    out = bytearray()
    counter = 0
    while len(out) < len(data):
        block = hashlib.sha256(key + counter.to_bytes(8, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(a ^ b for a, b in zip(data, out))


def encrypt_string(text: str, entropy: bytes = b"AALC") -> str:
    """加密字符串。Windows 使用当前用户凭据 (DPAPI)，Linux 使用本地密钥对称加密。"""

    if not text:
        return ""

    if IS_MAC:
        return _keychain_store(text, entropy.decode("utf-8"))

    data = text.encode("utf-8")

    if not IS_WINDOWS:
        from Cryptodome.Cipher import AES

        cipher = AES.new(hashlib.sha256(_get_linux_key() + entropy).digest(), AES.MODE_GCM)
        encrypted, tag = cipher.encrypt_and_digest(data)
        return "LNX2:" + base64.b64encode(cipher.nonce + tag + encrypted).decode("utf-8")

    # 加密数据（只能由同一用户在同一机器上解密）
    encrypted_data = win32crypt.CryptProtectData(
        data,
        None,  # 描述字符串（可选）
        entropy,  # 额外熵值（增强安全性）
        None,  # 保留
        None,  # 提示信息
        0,  # 默认标志：CRYPTPROTECT_UI_FORBIDDEN
    )
    # 返回Base64编码的加密结果
    return base64.b64encode(encrypted_data).decode("utf-8")


def decrypt_string(encrypted_b64: str, entropy: bytes = b"AALC") -> str:
    """解密字符串（与 encrypt_string 配对）"""
    if not encrypted_b64:
        return ""

    if encrypted_b64.startswith(_KEYCHAIN_PREFIX):
        return _keychain_load(encrypted_b64.removeprefix(_KEYCHAIN_PREFIX)) if IS_MAC else ""

    if not IS_WINDOWS and encrypted_b64.startswith("LNX2:"):
        try:
            from Cryptodome.Cipher import AES

            data = base64.b64decode(encrypted_b64[5:], validate=True)
            cipher = AES.new(hashlib.sha256(_get_linux_key() + entropy).digest(), AES.MODE_GCM, nonce=data[:16])
            return cipher.decrypt_and_verify(data[32:], data[16:32]).decode("utf-8")
        except (ValueError, OSError):
            return encrypted_b64

    if not IS_WINDOWS and encrypted_b64.startswith(_LINUX_ENC_PREFIX):
        try:
            encrypted = base64.b64decode(encrypted_b64[len(_LINUX_ENC_PREFIX):])
            key = _get_linux_key() + entropy
            return _xor_stream(encrypted, key).decode("utf-8")
        except Exception:
            return encrypted_b64

    if len(encrypted_b64) % 4 != 0:
        return encrypted_b64
    try:
        # 解码Base64
        encrypted_data = base64.b64decode(encrypted_b64)
    except Exception:
        return encrypted_b64

    if not IS_WINDOWS:
        # 非 Linux 前缀的密文在 Linux 上无法解密（Windows DPAPI 数据），按原样返回
        return encrypted_b64

    try:
        # 解密数据
        decrypted_data = win32crypt.CryptUnprotectData(
            encrypted_data,
            entropy,  # 必须与加密时相同的熵值
            None,  # 保留
            None,  # 提示信息
            0,  # 默认标志
        )
    except Exception:
        return encrypted_b64
    # 返回原始字符串
    return decrypted_data[1].decode("utf-8")


def _keychain_query(account: str) -> dict:
    return {
        Security.kSecClass: Security.kSecClassGenericPassword,
        Security.kSecAttrService: _KEYCHAIN_SERVICE,
        Security.kSecAttrAccount: account,
    }


def _keychain_store(text: str, account: str) -> str:
    query = _keychain_query(account)
    secret = {Security.kSecValueData: text.encode("utf-8")}
    status = Security.SecItemUpdate(query, secret)
    if status == Security.errSecItemNotFound:
        status, _ = Security.SecItemAdd({**query, **secret}, None)
    if status != Security.errSecSuccess:
        raise OSError(f"写入钥匙串失败 (OSStatus {status})")
    return _KEYCHAIN_PREFIX + account


def _keychain_load(account: str) -> str:
    query = {
        **_keychain_query(account),
        Security.kSecReturnData: True,
        Security.kSecMatchLimit: Security.kSecMatchLimitOne,
    }
    status, data = Security.SecItemCopyMatching(query, None)
    if status != Security.errSecSuccess or data is None:
        return ""
    return bytes(data).decode("utf-8")
