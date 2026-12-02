"""实际裁判原文版本登记表。

案例复核回执里的“可引用段”必须能落到这里的某一版原文，或者落到本次批量
请求显式上传、带版本号的原文快照。仅凭案例自己的转录文本不足以证明引用资格。
"""
from __future__ import annotations

import hashlib

_TXT_001_V1 = (
    "裁判原文（JD-2025-001，v1）：本院认为，合同中预先免除一方故意或者重大过失造成对方财产损失责任的条款，"
    "依照民法典第五百零六条应属无效。责任免除条款涉及当事人基本义务的，应当作限缩解释，不能扩张适用于重大违约情形。"
    "故原审认定免责条款不成立，并无不当。"
)

_TXT_001_V2 = (
    "裁判原文修订版（JD-2025-001，v2）：本院认为，合同中预先免除一方因故意或者重大过失造成对方财产损失责任的条款，"
    "依照民法典第五百零六条应属无效。责任免除条款涉及当事人基本义务的，应当作限缩解释，不得扩张适用于重大违约情形。"
    "原审据此认定该免责条款不生效力，结论予以维持。"
)

_TXT_002_V1 = (
    "裁判原文（JD-2025-002，v1）：本院认为，涉案合同第九条明确约定因一般过失造成的服务中断可免除赔偿责任，"
    "该约定不违反法律强制性规定，且不存在故意或重大过失情形，应认定免责条款成立，按合同文义适用。"
)

_TXT_003_V1 = (
    "裁判原文（JD-2025-003，v1）：本院认为，经营者以格式条款免除自身因故意或者重大过失造成消费者财产损失的责任，"
    "该免责约定依法无效；但就一般过失已经以显著方式提示并说明的，可按约定减轻责任。"
)

# 可直接用于界面“载入示例批次”的论点原文，必须逐字出现在对应版本原文中。
SEGMENT_001_NEGATIVE = (
    "合同中预先免除一方故意或者重大过失造成对方财产损失责任的条款，依照民法典第五百零六条应属无效"
)
SEGMENT_001_SCOPE = (
    "责任免除条款涉及当事人基本义务的，应当作限缩解释，不能扩张适用于重大违约情形"
)
SEGMENT_002_POSITIVE = (
    "涉案合同第九条明确约定因一般过失造成的服务中断可免除赔偿责任"
)


def _entry(judgment_id: str, case_no: str, court: str, versions: dict[str, str]) -> dict:
    return {
        "裁判编号": judgment_id,
        "案号": case_no,
        "法院": court,
        "versions": {
            version: {
                "原文版本": version,
                "裁判原文": text,
                "来源摘要": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "附件": f"judgment_{judgment_id}_{version}.txt",
                "附件可读": True,
            }
            for version, text in versions.items()
        },
    }


JUDGMENT_SOURCES: dict[str, dict] = {
    "JD-2025-001": _entry(
        "JD-2025-001", "（2025）京01民终4821号", "北京市第一中级人民法院",
        {"v1": _TXT_001_V1, "v2": _TXT_001_V2},
    ),
    "JD-2025-002": _entry(
        "JD-2025-002", "（2025）沪01民终7365号", "上海市第一中级人民法院",
        {"v1": _TXT_002_V1},
    ),
    "JD-2025-003": _entry(
        "JD-2025-003", "（2025）粤01民终1190号", "广州市中级人民法院",
        {"v1": _TXT_003_V1},
    ),
}

DEFAULT_SOURCE_VERSION = "v1"


def demo_batch() -> dict:
    """界面示例批次：三条案例，A01/A02 为同一裁判的两份转录，A03 结论相反；
    A02 在复核时暂时失去来源附件。"""
    return {
        "batch_id": "DEMO-2026-12-02",
        "submitted_by": "张法务",
        "cases": [
            {
                "case_id": "A01",
                "case_name": "某设备采购合同责任免除纠纷案（转录一）",
                "judgment_id": "JD-2025-001",
                "transcript_id": "T-001",
                "source_version": "v1",
                "conclusion": "责任免除条款不成立",
                "attachment_readable": True,
                "applies_to": "相对方对损失存在故意或重大过失、免责条款涉及基本义务",
                "points": [
                    {"point_id": "P1", "title": "故意或重大过失免责无效",
                     "segment": SEGMENT_001_NEGATIVE},
                    {"point_id": "P2", "title": "免责条款应作限缩解释",
                     "segment": SEGMENT_001_SCOPE},
                ],
            },
            {
                "case_id": "A02",
                "case_name": "某设备采购合同责任免除纠纷案（转录二）",
                "judgment_id": "JD-2025-001",
                "transcript_id": "T-002",
                "source_version": "v1",
                "conclusion": "责任免除条款不成立",
                "attachment": "runtime/sources/JD-2025-001-v1.txt",
                "attachment_readable": False,
                "applies_to": "相对方对损失存在故意或重大过失、免责条款涉及基本义务",
                "points": [
                    {"point_id": "P2-2", "title": "免责条款应作限缩解释",
                     "segment": SEGMENT_001_SCOPE},
                ],
            },
            {
                "case_id": "A03",
                "case_name": "某运维服务合同责任免除纠纷案",
                "judgment_id": "JD-2025-002",
                "transcript_id": "T-003",
                "source_version": "v1",
                "conclusion": "责任免除条款成立",
                "attachment_readable": True,
                "applies_to": "仅免除一般过失责任、约定明确且已以显著方式提示说明",
                "points": [
                    {"point_id": "P3", "title": "一般过失免责约定有效",
                     "segment": SEGMENT_002_POSITIVE},
                ],
            },
        ],
    }
