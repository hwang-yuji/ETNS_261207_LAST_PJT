"""증빙서류 개인정보 자동 판독 (OCR) 연결부.

업로드한 증빙 파일에 가려지지 않은 주민등록번호 뒷자리가 있는지 OCR 판독 프로그램에 물어본다.
- 있으면: 원본은 저장하지 않고 신청을 자동 반송(보완요청)한다.
  OCR이 뒷자리를 가린 사본(masked_preview)을 돌려주면 그 사본만 반송 내역에 남겨 사유와 함께 화면에서 보여준다.
  (우리 서버는 원본 이미지를 직접 그리거나 고치지 않는다 → 원본이 남을 일이 없다)
- 없으면: 원본을 저장하고 '자동 판독 통과'로 표시한다.
- OCR이 연결되지 않았으면: 지금처럼 담당자가 눈으로 확인한다.

이트너스 OCR 판독 프로그램 연동 원칙 (형식이 정해지면 _PROVIDERS에 함수 하나를 추가):
  사내망(또는 VPN·전용선)으로만 호출, 파일은 판독에만 쓰고 OCR 쪽에도 보관하지 않도록 설정,
  인증 토큰은 환경변수(OCR_TOKEN)로, 응답에는 판독 결과와 가린 사본만 받는다(인식한 글자 전체는 받지 않음).

Provider 함수: scan(data: bytes, mime: str, filename: str) -> ScanResult
"""
from dataclasses import dataclass

from flask import current_app


@dataclass
class ScanResult:
    rrn_unmasked: bool                    # 가려지지 않은 주민등록번호 뒷자리가 있는가
    masked_preview: bytes | None = None   # OCR이 뒷자리를 가려서 돌려준 사본 (PNG/JPEG)
    preview_mime: str = "image/png"


_PREVIEW_MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
_PROVIDERS = {}     # 예: {"etners-ocr": etners_ocr.scan}


def scanner():
    """설정된 판독 함수. 테스트는 OCR_SCANNER에 함수를 직접 넣는다. 없으면 None."""
    cfg = current_app.config
    fn = cfg.get("OCR_SCANNER")
    if callable(fn):
        return fn
    return _PROVIDERS.get(cfg.get("OCR_PROVIDER") or "")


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
