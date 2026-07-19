"""Streaming integrity verification for downloaded TB-V3 upgrade packages."""

from __future__ import annotations

import hashlib
import hmac
import os
import posixpath
import re
import shutil
import stat
import zipfile
from typing import NamedTuple
from urllib.parse import unquote, urlparse


_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_SAFE_PACKAGE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}\.zip$", re.IGNORECASE)
_MAX_ARCHIVE_MEMBERS = 20_000
_MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024


class IntegrityResult(NamedTuple):
    provided: bool
    verified: bool


def safe_upgrade_download_path(url: object, save_dir: str) -> str:
    """Return a package path that cannot escape ``save_dir``.

    Update URLs are server-provided. Decode before selecting the basename so an
    encoded Windows separator or drive prefix cannot turn into a local path.
    """
    parsed = urlparse(str(url or ""))
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("升级包下载地址必须是 HTTP(S) URL")

    decoded_path = unquote(parsed.path).replace("\\", "/")
    filename = posixpath.basename(decoded_path.rstrip("/")) or "update_package.zip"
    if not _SAFE_PACKAGE_NAME.fullmatch(filename):
        raise ValueError("升级包文件名无效")

    save_root = os.path.realpath(os.path.abspath(save_dir))
    candidate = os.path.realpath(os.path.abspath(os.path.join(save_root, filename)))
    try:
        contained = os.path.commonpath([save_root, candidate]) == save_root
    except ValueError:
        contained = False
    if not contained:
        raise ValueError("升级包保存路径无效")
    return candidate


def extract_upgrade_zip(package_path: str, destination: str) -> None:
    """Extract a bounded ZIP without traversal, links, or duplicate targets."""
    root = os.path.realpath(os.path.abspath(destination))
    os.makedirs(root, exist_ok=True)

    with zipfile.ZipFile(package_path, "r") as archive:
        members = archive.infolist()
        if len(members) > _MAX_ARCHIVE_MEMBERS:
            raise ValueError("升级包文件数量超过安全限制")
        if sum(max(0, item.file_size) for item in members) > _MAX_ARCHIVE_BYTES:
            raise ValueError("升级包解压后大小超过安全限制")

        targets = set()
        for item in members:
            normalized = item.filename.replace("\\", "/")
            parts = [part for part in normalized.split("/") if part not in {"", "."}]
            if (
                not parts
                or normalized.startswith("/")
                or any(part == ".." for part in parts)
                or re.match(r"^[A-Za-z]:", parts[0])
            ):
                raise ValueError("升级包包含非法路径")

            mode = (item.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError("升级包不能包含符号链接")

            target = os.path.realpath(os.path.join(root, *parts))
            try:
                contained = os.path.commonpath([root, target]) == root
            except ValueError:
                contained = False
            if not contained:
                raise ValueError("升级包包含越界路径")

            target_key = os.path.normcase(target)
            if target_key in targets:
                raise ValueError("升级包包含重复路径")
            targets.add(target_key)

            if item.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(item, "r") as source, open(target, "xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)


def verify_file_sha256(path: str, expected_sha256: object) -> IntegrityResult:
    """Stream ``path`` and compare it with an optional expected SHA-256 value."""
    expected = str(expected_sha256 or "").strip()
    if not expected:
        return IntegrityResult(provided=False, verified=False)
    if not _SHA256.fullmatch(expected):
        raise ValueError("服务器返回的升级包 SHA-256 格式无效")

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return IntegrityResult(
        provided=True,
        verified=hmac.compare_digest(digest.hexdigest(), expected.lower()),
    )


def verify_or_remove_upgrade(path: str, expected_sha256: object) -> IntegrityResult:
    """Verify an upgrade and remove it before raising on a provided-hash failure."""
    try:
        result = verify_file_sha256(path, expected_sha256)
        if result.provided and not result.verified:
            raise ValueError("升级包 SHA-256 校验失败，文件可能已损坏或被篡改")
        return result
    except Exception:
        try:
            if os.path.isfile(path) or os.path.islink(path):
                os.remove(path)
        except OSError:
            pass
        raise
