import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
from urllib.error import HTTPError
from urllib.request import urlopen, Request

REPO = "tkdwo1224-cmd/AI-labor-supporter"
ASSET = "AI-Labor-Supporter-Setup.exe"


def version(tag):
    if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
        raise ValueError("배포 버전 형식을 확인할 수 없습니다.")
    return tuple(int(s) for s in tag.lstrip("v").split("."))


def fetch(url, limit):
    with urlopen(
        Request(url, headers={"User-Agent": "AI-Labor-Supporter"}), timeout=40
    ) as resp:
        body = resp.read(limit + 1)
    if len(body) > limit:
        raise ValueError("배포 파일 크기가 허용 범위를 초과했습니다.")
    return body


def verify(raw, signature, key):
    n = int.from_bytes(base64.b64decode(key["n"]), "big")
    e = int.from_bytes(base64.b64decode(key["e"]), "big")
    size = (n.bit_length() + 7) // 8
    sig = base64.b64decode(signature, validate=True)
    if size < 256 or len(sig) != size or int.from_bytes(sig, "big") >= n:
        return False
    block = pow(int.from_bytes(sig, "big"), e, n).to_bytes(size, "big")
    digestinfo = (
        bytes.fromhex("3031300d060960864801650304020105000420")
        + hashlib.sha256(raw).digest()
    )
    expected = (
        b"\x00\x01" + b"\xff" * (size - len(digestinfo) - 3) + b"\x00" + digestinfo
    )
    return secrets.compare_digest(block, expected)


def check(store, current, key_path):
    try:
        meta = json.loads(
            fetch("https://api.github.com/repos/" + REPO + "/releases/latest", 750000)
        )
    except HTTPError as e:
        if e.code == 404:
            return {"state": "current", "message": "공개된 다음 정식 버전이 없습니다."}
        raise ValueError("GitHub 업데이트 조회를 완료하지 못했습니다.") from None
    tag = meta["tag_name"]
    if version(tag) <= version(current):
        return {"state": "current", "message": "최신 정식 버전을 사용 중입니다."}
    if tag == store.settings().get("failed_release"):
        return {
            "state": "held",
            "message": "복구한 버전입니다. 다음 배포를 기다립니다.",
        }
    base = f"https://github.com/{REPO}/releases/download/{tag}/"
    raw = fetch(base + "release.json", 16000)
    sig = fetch(base + "release.sig", 5000).strip()
    if not verify(raw, sig, json.loads(Path(key_path).read_text("utf-8-sig"))):
        raise ValueError("배포 서명 검증에 실패했습니다.")
    manifest = json.loads(raw)
    if manifest.get("version") != tag.lstrip("v") or manifest.get("file") != ASSET:
        raise ValueError("배포 정보가 일치하지 않습니다.")
    staged = store.folder / "updates"
    staged.mkdir(exist_ok=True)
    final = staged / (tag + ".exe")

    def matches(p):
        return p.exists() and hashlib.sha256(
            p.read_bytes()
        ).hexdigest() == manifest.get("sha256")

    if not matches(final):
        blob = fetch(base + ASSET, 100_000_000)
        if hashlib.sha256(blob).hexdigest() != manifest.get("sha256"):
            raise ValueError("설치 파일 검증에 실패했습니다.")
        tmp = staged / (tag + ".part")
        tmp.write_bytes(blob)
        os.replace(tmp, final)
    return {
        "state": "ready",
        "message": tag + " 업데이트 준비 완료",
        "path": str(final),
        "tag": tag,
    }
