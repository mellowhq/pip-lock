"""GitHubのリリースを見て、新しい版があればインストーラーを取ってくる"""
import hashlib
import json
import tempfile
import urllib.request
from pathlib import Path

from version import REPO, VERSION

ASSET = "PiPLock-Setup.exe"


def number(text):
    return tuple(int(part) for part in text.lstrip("v").split("."))


def pick_update(release, current, repo):
    """新しい版なら (版, URL, ハッシュ値) を返す"""
    if number(release["tag_name"]) <= number(current):
        return None
    for asset in release.get("assets", []):
        url, digest = asset.get("browser_download_url", ""), asset.get("digest") or ""
        # 自分のリポジトリから配られ、中身を照合できるファイルだけを使う
        if (asset.get("name") == ASSET and url.startswith(f"https://github.com/{repo}/releases/download/")
                and digest.startswith("sha256:")):
            return release["tag_name"], url, digest[7:]
    return None


def check():
    if not REPO:
        return None
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "PiPLock"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return pick_update(json.load(response), VERSION, REPO)


def download(url, digest, progress=None):
    """progress には 0〜100 の達成率を渡す（大きさが分からないときは呼ばない）"""
    with urllib.request.urlopen(url, timeout=60) as response:
        total = int(response.headers.get("Content-Length") or 0)
        data, last = bytearray(), -1
        while chunk := response.read(256 * 1024):
            data += chunk
            percent = min(100, len(data) * 100 // total) if total else -1
            if progress and percent > last:
                progress(percent)
                last = percent
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("ダウンロードしたファイルが壊れているか、中身が一致しない")
    path = Path(tempfile.mkdtemp()) / ASSET
    path.write_bytes(data)
    return path
