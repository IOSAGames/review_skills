"""Project-local EVC identity. Never pass seed bytes as command line arguments."""
import base64
import os
import re
import secrets
import shutil
import subprocess

from project_layout import PUBLISHER

SEED = '.evc-signing/ed25519.seed'
IGNORE = '/.evc-signing/'
LEGACY_PUBLISHER = 'lib/src/patch_signature.dart'
KEY_DECL = re.compile(r'''(?m)^\s*const\s+(?:String\s+)?platformPublisherKey\s*=\s*['"]([^'"]*)['"]\s*;''')


def public_key(seed):
    if len(seed) != 32:
        raise ValueError('项目 Ed25519 种子必须为 32 字节，请恢复原文件')
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    except ImportError:
        # RFC 8410 PKCS#8 and SubjectPublicKeyInfo wrappers for raw Ed25519 keys.
        openssl = shutil.which('openssl')
        error = '生成或核对公钥需要支持 Ed25519 的 OpenSSL 或 Python cryptography'
        if not openssl:
            raise ValueError(error)
        pkcs8 = bytes.fromhex('302e020100300506032b657004220420') + seed
        spki = bytes.fromhex('302a300506032b6570032100')
        process = subprocess.run(
            [openssl, 'pkey', '-inform', 'DER', '-pubout', '-outform', 'DER'],
            input=pkcs8, capture_output=True, timeout=15, check=False)
        if process.returncode or not process.stdout.startswith(spki) or len(process.stdout) != len(spki) + 32:
            raise ValueError(error)
        raw = process.stdout[len(spki):]
    else:
        raw = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode('ascii')


def publisher(text):
    matches = KEY_DECL.findall(text)
    if len(matches) != 1 or not re.fullmatch(r'[A-Za-z0-9+/]{43}=', matches[0]):
        raise ValueError('无法确认已有 platformPublisherKey，请核对项目公钥，避免更换签名身份')
    return matches[0]


def key_file(root):
    path = root / SEED
    if path.parent.is_symlink() or path.is_symlink() or path.resolve() != path:
        raise ValueError('项目签名目录或密钥文件不能是链接')
    return path


def signing_plan(root, *, first_install, apply, publisher_file=PUBLISHER):
    """Return (status, public key, bytes to create). A preview never issues a key."""
    current, legacy = root / publisher_file, root / LEGACY_PUBLISHER
    previous = current if current.exists() else legacy
    pinned = publisher(previous.read_text(encoding='utf-8-sig')) if previous.is_file() else None
    path = key_file(root)
    if path.exists():
        if not path.is_file() or path.stat().st_size != 32:
            raise ValueError(f'{SEED} 应为 32 字节的项目密钥，请恢复原文件')
        actual = public_key(path.read_bytes())
        if pinned and actual != pinned:
            raise ValueError('项目 .seed 与 Runner 公钥不匹配，请恢复同一项目的签名密钥')
        return 'reused', actual, None
    if pinned:
        return 'public_only', pinned, None
    if not first_install:
        raise ValueError('现有工程缺失签名公钥与密钥，请从项目备份恢复')
    if not apply:
        return 'will_generate', '', None
    seed = secrets.token_bytes(32)
    return 'generated', public_key(seed), seed


def create_seed(path, seed):
    """Exclusive creation also protects an overlapping installation."""
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(seed)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
