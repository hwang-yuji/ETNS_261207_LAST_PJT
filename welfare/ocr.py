"""증빙서류 개인정보 자동 판독 (OCR) 연결부.

업로드한 증빙 파일에 가려지지 않은 주민등록번호 뒷자리가 있는지 OCR 판독 프로그램에 물어본다.
- 있으면: 원본은 저장하지 않고 신청을 자동 반송(보완 요청)한다.
  OCR이 뒷자리를 가린 사본(masked_preview)을 돌려주면 그 사본만 반송 내역에 남겨 사유와 함께 화면에서 보여준다.
  (우리 서버는 원본 이미지를 직접 그리거나 고치지 않는다 → 원본이 남을 일이 없다)
- 없으면: 원본을 저장하고 '자동 판독 통과'로 표시한다.
- OCR이 연결되지 않았으면: 지금처럼 담당자가 눈으로 확인한다.

이트너스 OCR 판독 프로그램 연동 원칙 (형식이 정해지면 _PROVIDERS에 함수 하나를 추가):
  사내망(또는 VPN·전용선)으로만 호출, 파일은 판독에만 쓰고 OCR 쪽에도 보관하지 않도록 설정,
  인증 토큰은 환경변수(OCR_TOKEN)로, 응답에는 판독 결과와 가린 사본만 받는다(인식한 글자 전체는 받지 않음).

Provider 함수: scan(data: bytes, mime: str, filename: str) -> ScanResult
"""
import re
import struct
import zlib
from dataclasses import dataclass

from flask import current_app


@dataclass
class ScanResult:
    rrn_unmasked: bool                    # 가려지지 않은 주민등록번호 뒷자리가 있는가
    masked_preview: bytes | None = None   # OCR이 뒷자리를 가려서 돌려준 사본 (PNG/JPEG)
    preview_mime: str = "image/png"


_PREVIEW_MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
_PROVIDERS = {}     # 예: {"etners-ocr": etners_ocr.scan}


# ---------------------------------------------------------------- 시연용 판독기 (실제 OCR 아님)
DEMO_SETTING = "DEMO_OCR"       # 관리자 '회사 관리 > 시연 설정'에서 켜고 끈다 (설정 표, '1'이면 켬)
_RRN = re.compile(rb"(?<![0-9])[0-9]{6}\s*-\s*[1-4][0-9]{6}(?![0-9])")
_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)


def demo_scan(data, mime, filename):
    """PDF 안의 글자(텍스트 층)에서 '000000-0000000' 꼴의 가려지지 않은 주민번호를 찾는다.

    그림을 읽는 진짜 OCR이 아니라 시연용이다: 글자가 들어 있는 PDF만 판독하고,
    사진·스캔 이미지(JPG·PNG)는 판독하지 않고 담당자 확인으로 넘긴다(None).
    """
    if not data.startswith(b"%PDF"):
        return None
    texts = [data]
    for m in _STREAM.finditer(data):           # 압축된 글자 흐름도 풀어서 본다
        try:
            texts.append(zlib.decompress(m.group(1)))
        except zlib.error:
            pass
    if any(_RRN.search(t) for t in texts):
        return ScanResult(rrn_unmasked=True, masked_preview=demo_preview_png())
    return ScanResult(rrn_unmasked=False)


def demo_preview_png(width=360, height=240):
    """'가린 사본' 예시 그림: 글줄은 회색 막대, 주민번호 뒷자리 자리는 검은 칸 (원본 내용은 담지 않는다)."""
    rows = [[(255, 255, 255)] * width for _ in range(height)]

    def box(x0, y0, x1, y1, color):
        for y in range(y0, y1):
            rows[y][x0:x1] = [color] * (x1 - x0)

    box(24, 24, 220, 40, (120, 120, 120))
    for i, y in enumerate(range(64, 200, 24)):
        box(24, y, 24 + (300 if i % 2 else 240), y + 10, (200, 200, 200))
    box(150, 110, 250, 130, (20, 20, 20))
    raw = b"".join(b"\x00" + bytes(c for px in r for c in px) for r in rows)

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


_PROVIDERS["demo"] = demo_scan


def demo_on():
    from .db import get_db
    from .services import get_setting
    return get_setting(get_db(), DEMO_SETTING) == "1"


def is_demo():
    """지금 쓰는 판독기가 시연용인가 (화면에 '시연용 판독'이라고 알리기 위해)."""
    return scanner() is demo_scan


def scanner():
    """설정된 판독 함수. 테스트는 OCR_SCANNER에 함수를 직접 넣는다. 없으면 None.

    실제 OCR(WELFARE_OCR_PROVIDER)이 연결돼 있으면 그것을, 아니면 관리자가 켠 시연용 판독기를 쓴다.
    """
    cfg = current_app.config
    fn = cfg.get("OCR_SCANNER")
    if callable(fn):
        return fn
    fn = _PROVIDERS.get(cfg.get("OCR_PROVIDER") or "")
    if fn is None and demo_on():
        return demo_scan
    return fn


def enabled():
    return scanner() is not None


def scan(item):
    """업로드 1개를 판독한다. OCR이 없거나 실패하면 None (담당자가 직접 확인)."""
    fn = scanner()
    if fn is None:
        return None
    try:
        result = fn(item["data"], item.get("mime") or "", item["name"])
    except Exception as e:      # OCR 장애로 신청이 막히지 않게: 담당자 확인으로 넘긴다
        current_app.logger.warning("OCR 판독 실패 %s: %s", item["name"], e)
        return None
    if result is not None and result.masked_preview is not None:
        mime = next((m for sig, m in _PREVIEW_MAGIC.items() if result.masked_preview.startswith(sig)), None)
        if mime is None:        # 이미지가 아닌 사본은 버린다
            result.masked_preview = None
        else:
            result.preview_mime = mime
    return result
