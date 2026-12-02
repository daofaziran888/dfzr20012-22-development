"""案例库复核回执：同一批次核验多条待收录案例的引用资格。

业务约束（与需求一一对应）：
- 同一裁判的多份转录只构成一个独立依据，建议里按裁判归并；
- 同一批次重复提交是幂等的，不会重复收录、也不会覆盖既有回执；
- 可引用段必须逐字落在实际裁判原文的某一版（登记版本或本次上传快照）；
- 来源附件读不到的案例标为待补证，不能进入建议依据，也不能算已收录；
- 相反结论同时保留，不能因为到达先后而抹掉一方；
- 两方结论都能引用时，建议必须写明各自的适用情形；
- 修正建议按回执取证；送审只能送实际有依据的段落。
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.services.judgment_registry import (
    DEFAULT_SOURCE_VERSION,
    JUDGMENT_SOURCES,
)
from app.store import store

INTERNAL_MODULE = "__knowledge_review"

# 结论极性：用于判断“相反结论”，而不是用提交顺序决定谁留下。
_NEGATIVE = ("不成立", "无效", "驳回", "不予支持", "不生效")
_POSITIVE = ("成立", "有效", "支持", "生效", "予以维持")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _norm(value: Any) -> str:
    return str(value or "").strip()


def conclusion_polarity(conclusion: str) -> str:
    """把裁判结论归一成“否定/肯定/未知”，用于识别相反结论。"""
    text = _norm(conclusion)
    if any(word in text for word in _NEGATIVE):
        return "否定"
    if any(word in text for word in _POSITIVE):
        return "肯定"
    return "未知"


def _attachment_readable(case: dict[str, Any]) -> tuple[bool, str]:
    """附件可读性以实际探测为准；补齐后再次提交时以显式标记或文件存在为准。"""
    if isinstance(case.get("source_text"), str) and case["source_text"].strip():
        return True, ""            # 本次随批次上传的原文快照
    attachment = _norm(case.get("attachment"))
    if attachment:
        path = Path(attachment)
        if not path.is_absolute():
            path = Path.cwd() / path
        if path.is_file():
            return True, ""
        if case.get("attachment_readable") is True:
            return True, ""        # 已补齐附件，显式确认可读
        return False, f"来源附件不可读：{attachment}"
    if case.get("attachment_readable") is False:
        return False, "来源附件暂时读不到"
    return True, ""


def _resolve_source(case: dict[str, Any], judgment_id: str, version: str) -> str:
    """优先使用本次提交的原文快照，其次使用登记的实际原文版本。"""
    uploaded = case.get("source_text")
    if isinstance(uploaded, str) and uploaded.strip():
        return uploaded
    registered = JUDGMENT_SOURCES.get(judgment_id, {}).get("versions", {}).get(version)
    if registered:
        return str(registered.get("裁判原文", ""))
    return ""


def _source_meta(judgment_id: str, version: str, text: str, origin: str = "登记原文版本") -> dict[str, Any]:
    entry = JUDGMENT_SOURCES.get(judgment_id, {})
    return {
        "裁判编号": judgment_id,
        "案号": entry.get("案号", ""),
        "法院": entry.get("法院", ""),
        "实际原文版本": version,
        "来源摘要": _digest(text) if text else "",
        "来源方式": origin,
    }


def _segments_of(case: dict[str, Any]) -> list[dict[str, Any]]:
    points = case.get("points")
    if isinstance(points, list) and points:
        rows = []
        for index, point in enumerate(points):
            if not isinstance(point, dict):
                continue
            rows.append({
                "point_id": _norm(point.get("point_id")) or f"P{index + 1}",
                "title": _norm(point.get("title")),
                "segment": _norm(point.get("segment")),
            })
        return rows
    # 兼容只给单段原文的提交形式。
    segment = _norm(case.get("segment"))
    if segment:
        return [{"point_id": "P1", "title": _norm(case.get("title")), "segment": segment}]
    return []


def _canonical_cases(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """固定字段顺序，用来识别“同一份证据的重复提交”。"""
    canonical = []
    for case in cases:
        canonical.append({
            "case_id": _norm(case.get("case_id")),
            "case_name": _norm(case.get("case_name")),
            "judgment_id": _norm(case.get("judgment_id")).upper(),
            "transcript_id": _norm(case.get("transcript_id")),
            "source_version": _norm(case.get("source_version")) or DEFAULT_SOURCE_VERSION,
            "conclusion": _norm(case.get("conclusion")),
            "attachment": _norm(case.get("attachment")),
            "attachment_readable": case.get("attachment_readable", True) is not False,
            "source_text": _norm(case.get("source_text")),
            "applies_to": _norm(case.get("applies_to")),
            "points": _segments_of(case),
        })
    return canonical


class KnowledgeReviewService:
    MODULE = INTERNAL_MODULE
    ENTITY = "案例复核回执"

    # ---------------------------------------------------------------- 查询
    def list_receipts(self, *, page: int = 1, size: int = 20) -> tuple[list[dict], int]:
        rows = list(store.rows(self.MODULE))
        rows.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
        start = (page - 1) * size
        return rows[start:start + size], len(rows)

    def get_receipt(self, receipt_id: str) -> dict[str, Any] | None:
        key = _norm(receipt_id)
        return next(
            (row for row in store.rows(self.MODULE)
             if _norm(row.get("receipt_id")) == key),
            None,
        )

    def get_attempt(self, receipt: dict[str, Any], attempt_no: int | None = None) -> dict | None:
        attempts = receipt.get("attempts", [])
        if not attempts:
            return None
        if attempt_no is None:
            attempt_no = int(receipt.get("latest_attempt") or attempts[-1]["attempt_no"])
        return next(
            (item for item in attempts if int(item.get("attempt_no", 0)) == attempt_no),
            None,
        )

    # ---------------------------------------------------------------- 提交
    def submit_batch(self, payload: dict[str, Any]) -> dict[str, Any]:
        receipt_id = _norm(payload.get("receipt_id"))
        if receipt_id:
            return self.retry_batch(receipt_id, payload)

        batch_id = _norm(payload.get("batch_id"))
        if not batch_id:
            return {"ok": False, "message": "缺少批次编号 batch_id", "receipt": None,
                    "suggestion": None, "attempt_no": None}
        cases = payload.get("cases")
        if not isinstance(cases, list) or not cases:
            return {"ok": False, "message": "批次中没有待复核案例", "receipt": None,
                    "suggestion": None, "attempt_no": None}

        # 同一批次编号重复提交：直接返回原回执，不新增尝试、不重复收录。
        existing = next(
            (row for row in store.rows(self.MODULE)
             if _norm(row.get("batch_id")) == batch_id),
            None,
        )
        if existing is not None:
            attempt = self.get_attempt(existing)
            suggestion = self._find_suggestion(
                existing["receipt_id"], int(attempt["attempt_no"]) if attempt else 0)
            return {
                "ok": True,
                "message": f"批次 {batch_id} 已复核过，返回原回执，未重复收录",
                "receipt": existing,
                "suggestion": suggestion,
                "attempt_no": attempt.get("attempt_no") if attempt else None,
                "idempotent": True,
            }

        return self._evaluate_and_store(
            batch_id=batch_id,
            submitted_by=_norm(payload.get("submitted_by")) or "法务",
            cases=[case for case in cases if isinstance(case, dict)],
            receipt=None,
            trigger="首次提交",
        )

    def retry_batch(self, receipt_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        receipt = self.get_receipt(receipt_id)
        if receipt is None:
            return {"ok": False, "message": f"复核回执 {receipt_id} 不存在", "receipt": None,
                    "suggestion": None, "attempt_no": None}

        base = self.get_attempt(receipt, int(receipt.get("latest_attempt") or 1))
        base_cases = [dict(case) for case in (base or {}).get("batch_snapshot", {}).get("cases", [])]
        updates = payload.get("cases")
        if isinstance(updates, list) and updates:
            by_id = {_norm(case.get("case_id")): case for case in base_cases}
            for update in updates:
                if not isinstance(update, dict):
                    continue
                case_id = _norm(update.get("case_id"))
                if case_id in by_id:
                    merged = {**by_id[case_id], **update}
                    by_id[case_id] = merged
                else:
                    by_id[case_id] = update
            base_cases = list(by_id.values())

        return self._evaluate_and_store(
            batch_id=_norm(receipt.get("batch_id")),
            submitted_by=_norm(payload.get("submitted_by"))
            or _norm(receipt.get("submitted_by")) or "法务",
            cases=base_cases,
            receipt=receipt,
            trigger="原回执重试",
        )

    # ------------------------------------------------------- 核验与持久化
    def _evaluate_and_store(
        self,
        *,
        batch_id: str,
        submitted_by: str,
        cases: list[dict[str, Any]],
        receipt: dict[str, Any] | None,
        trigger: str,
    ) -> dict[str, Any]:
        canonical = _canonical_cases(cases)
        fingerprint = _digest(json.dumps(
            {"batch_id": batch_id, "cases": canonical},
            ensure_ascii=False, sort_keys=True,
        ))

        # 同一回执里出现完全相同的证据：返回已有尝试，不重复生成建议。
        if receipt is not None:
            for attempt in receipt.get("attempts", []):
                if attempt.get("fingerprint") == fingerprint:
                    suggestion = self._find_suggestion(
                        receipt["receipt_id"], int(attempt["attempt_no"]))
                    return {
                        "ok": True,
                        "message": f"回执 {receipt['receipt_id']} 已包含相同证据的第"
                                   f"{attempt['attempt_no']}次结果，未新增",
                        "receipt": receipt,
                        "suggestion": suggestion,
                        "attempt_no": attempt["attempt_no"],
                        "idempotent": True,
                    }

        cases = canonical
        results = self._evaluate_cases(cases)
        collection = self._collect_cases(results, submitted_by)
        for result in results:
            result["收录状态"] = collection.get(result["case_id"], "未收录")
            result["知识记录ID"] = collection.get(f"{result['case_id']}#id")

        attempt_no = 1 if receipt is None else int(receipt.get("latest_attempt") or 0) + 1
        attempt = {
            "attempt_no": attempt_no,
            "触发方式": trigger,
            "提交时间": _now(),
            "提交人": submitted_by,
            "fingerprint": fingerprint,
            "batch_snapshot": {"batch_id": batch_id, "submitted_by": submitted_by,
                               "cases": cases},
            "cases": results,
            "summary": self._summarise(results),
            "suggestion_id": None,
            "notice": self._attempt_notice(results),
        }

        receipt_record = self._store_attempt(
            receipt, batch_id, submitted_by, attempt)
        suggestion = self._create_suggestion(receipt_record, attempt)
        attempt["suggestion_id"] = suggestion.get("id") if suggestion else None
        receipt_record["suggestion_ids"] = [
            item.get("suggestion_id") for item in receipt_record["attempts"]
            if item.get("suggestion_id")
        ]
        self._save_receipt(receipt_record)

        summary = attempt["summary"]
        if summary["待补证"]:
            message = (f"批次已受理：{summary['待补证']} 条案例来源待补证，"
                       f"已按现有已获准引用的段落生成修正建议")
        elif summary["核验不通过"]:
            message = "批次已复核：存在无法定位到原文版本的引用段，详见回执逐条结果"
        else:
            message = "批次复核完成：全部可引用段均已定位到实际裁判原文版本"

        return {
            "ok": True,
            "message": message,
            "receipt": receipt_record,
            "suggestion": suggestion,
            "attempt_no": attempt_no,
            "idempotent": False,
        }

    def _evaluate_cases(self, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        judgment_first: dict[str, str] = {}
        judgment_first_citable: dict[str, str] = {}
        judgment_digest: dict[str, str] = {}

        for case in cases:
            case_id = _norm(case.get("case_id"))
            judgment_id = _norm(case.get("judgment_id")).upper()
            transcript_id = _norm(case.get("transcript_id")) or f"{judgment_id}-{case_id}"
            version = _norm(case.get("source_version")) or DEFAULT_SOURCE_VERSION
            conclusion = _norm(case.get("conclusion"))
            points_in = _segments_of(case)

            result: dict[str, Any] = {
                "case_id": case_id,
                "案例名称": _norm(case.get("case_name")),
                "裁判编号": judgment_id,
                "转录编号": transcript_id,
                "来源版本": version,
                "裁判结论": conclusion,
                "结论极性": conclusion_polarity(conclusion),
                "转录关系": "独立转录",
                "重复于": "",
                "独立依据": True,
                "核验状态": "已核验",
                "引用资格": "获准引用",
                "可引用": False,
                "待补证原因": "",
                "segments": [],
                "points": [],
                "alignment": {},
            }
            if not case_id:
                result.update({"核验状态": "无效", "引用资格": "不可引用",
                               "待补证原因": "缺少案例编号 case_id"})
                results.append(result)
                continue
            if case_id in seen_ids:
                result.update({"核验状态": "无效", "引用资格": "不可引用",
                               "待补证原因": f"批次内案例编号 {case_id} 重复"})
                results.append(result)
                continue
            seen_ids.add(case_id)
            if not judgment_id:
                result.update({"核验状态": "无效", "引用资格": "不可引用",
                               "待补证原因": "缺少裁判编号 judgment_id"})
                results.append(result)
                continue

            readable, reason = _attachment_readable(case)
            source = _resolve_source(case, judgment_id, version) if readable else ""
            if not readable:
                result.update({"核验状态": "待补证", "引用资格": "待补证",
                               "待补证原因": reason})
            elif not source:
                result.update({"核验状态": "待补证", "引用资格": "待补证",
                               "待补证原因": f"未取得裁判 {judgment_id} 的{version}原文"})
            else:
                origin = ("本次提交原文快照"
                          if isinstance(case.get("source_text"), str) and case["source_text"].strip()
                          else "登记原文版本")
                meta = _source_meta(judgment_id, version, source, origin)
                result["alignment"] = meta
                verified_segments = []
                for point in points_in:
                    segment = point["segment"]
                    start = source.find(segment) if segment else -1
                    verified = bool(segment) and start >= 0
                    point_result = {
                        "point_id": point["point_id"],
                        "title": point["title"],
                        "segment": segment,
                        "核验": "通过" if verified else "不通过",
                        "原文起止": [start, start + len(segment)] if verified else [],
                    }
                    result["points"].append(point_result)
                    if verified:
                        segment_pointer = {
                            "case_id": case_id,
                            "judgment_id": judgment_id,
                            "transcript_id": transcript_id,
                            "point_id": point["point_id"],
                            "title": point["title"],
                            "segment": segment,
                            "实际原文版本": meta["实际原文版本"],
                            "来源摘要": meta["来源摘要"],
                            "案号": meta["案号"],
                            "原文起止": point_result["原文起止"],
                            "applies_to": _norm(case.get("applies_to")),
                            "裁判结论": conclusion,
                        }
                        result["segments"].append(segment_pointer)
                        verified_segments.append(point_result)

                if verified_segments and len(verified_segments) == len(points_in):
                    result["核验状态"] = "已核验"
                    result["可引用"] = True
                    result["引用资格"] = "获准引用"
                elif verified_segments:
                    result["核验状态"] = "部分通过"
                    result["可引用"] = True
                    result["引用资格"] = "部分段落获准引用"
                else:
                    result["核验状态"] = "核验不通过"
                    result["引用资格"] = "不可引用"
                    result["待补证原因"] = (
                        "引用段无法在实际裁判原文中找到；"
                        if points_in else "未提交可核验的引用段；"
                    )

            if result["segments"]:
                # 只有真正可引用的转录才能占住“独立依据”的位置；
                # 待补证的转录即便排在前面，也不影响后面转录成为依据。
                if judgment_id in judgment_first_citable:
                    result["独立依据"] = False
                    result["重复于"] = judgment_first_citable[judgment_id]
                    result["引用资格"] = result["引用资格"].replace(
                        "获准引用", "获准引用（仅作同裁判补充转录）")
                    for segment in result["segments"]:
                        segment["独立依据"] = False
                        segment["重复于"] = judgment_first_citable[judgment_id]
                else:
                    judgment_first_citable[judgment_id] = case_id
                    for segment in result["segments"]:
                        segment["独立依据"] = True
            else:
                result["独立依据"] = False

            # 同一裁判的多份转录只做标注：谁是“独立依据”由可引用转录的先后决定，
            # 排在前面的待补证转录不能把后面核验通过的转录挤成重复件。
            if judgment_id in judgment_first:
                result["转录关系"] = f"重复转录（与 {judgment_first[judgment_id]} 同裁判 {judgment_id}）"
                result["重复于"] = result["重复于"] or judgment_first[judgment_id]
            else:
                judgment_first[judgment_id] = case_id

            digest = result.get("alignment", {}).get("来源摘要", "")
            if digest:
                if judgment_id in judgment_digest and judgment_digest[judgment_id] != digest:
                    result["转录关系"] += "；与同裁判其他转录所据版本不一致"
                judgment_digest.setdefault(judgment_id, digest)

            results.append(result)
        return results

    def _collect_cases(
        self, results: list[dict[str, Any]], submitted_by: str,
    ) -> dict[str, str]:
        """把可引用案例写入案例库；按裁判+转录去重，重复批次不重复收录。"""
        collected: dict[str, str] = {}
        with store.edit("knowledge"):
            rows = store.rows("knowledge")
            existing = {
                (_norm(row.get("_judgment_id")).upper(), _norm(row.get("_transcript_id"))): row
                for row in rows
                if row.get("_judgment_id")
            }
            max_id = max((int(row.get("id", 0)) for row in rows), default=0)
            for result in results:
                if not result.get("可引用"):
                    collected[result["case_id"]] = "待补证（未收录）" if result["核验状态"] == "待补证" else "核验不通过（未收录）"
                    continue
                key = (result["裁判编号"], result["转录编号"])
                if key in existing:
                    row = existing[key]
                    collected[result["case_id"]] = "已收录（沿用已有记录）"
                    collected[f"{result['case_id']}#id"] = str(row.get("id"))
                    continue
                max_id += 1
                row = {
                    "id": max_id,
                    "案例名称": result["案例名称"] or f"{result['裁判编号']} 案例",
                    "案由分类": "合同纠纷",
                    "裁判结果": result["裁判结论"],
                    "收录日期": date.today().isoformat(),
                    "登记编号": f"KNOW-{max_id:04d}",
                    "负责人": submitted_by,
                    "生效版本": result["来源版本"],
                    "备注说明": (
                        f"由案例复核回执收录；裁判 {result['裁判编号']}（{result['转录编号']}），"
                        f"实际原文版本 {result['来源版本']}，来源摘要 "
                        f"{result.get('alignment', {}).get('来源摘要', '')[:16]}"
                        + ("；同一裁判的重复转录" if not result["独立依据"] else "")
                    ),
                    "status": "已确认",
                    "pending": False,
                    "abnormal": False,
                    "_judgment_id": result["裁判编号"],
                    "_transcript_id": result["转录编号"],
                    "_independent_basis": result["独立依据"],
                    "_duplicate_of": result.get("重复于", ""),
                    "_source_version": result["来源版本"],
                    "_source_digest": result.get("alignment", {}).get("来源摘要", ""),
                }
                rows.append(row)
                existing[key] = row
                collected[result["case_id"]] = "已收录"
                collected[f"{result['case_id']}#id"] = str(max_id)
        return collected

    def _summarise(self, results: list[dict[str, Any]]) -> dict[str, Any]:
        citable = [row for row in results if row.get("可引用")]
        judgments = {
            row["裁判编号"] for row in citable if row.get("独立依据")
        }
        pending = [row["case_id"] for row in results if row["核验状态"] == "待补证"]
        failed = [row["case_id"] for row in results
                  if row["核验状态"] in ("核验不通过", "无效")]
        duplicates = [row["case_id"] for row in results
                      if row.get("转录关系", "").startswith("重复转录")]
        polarities = {row["结论极性"] for row in citable if row["结论极性"] != "未知"}
        return {
            "案例数": len(results),
            "可引用案例数": len(citable),
            "独立依据数": len(judgments),
            "独立依据": sorted(judgments),
            "重复转录": duplicates,
            "待补证": pending,
            "核验不通过": failed,
            "相反结论": len(polarities) > 1,
            "结论极性": sorted(polarities),
            "可引用案例": [row["case_id"] for row in citable],
        }

    def _attempt_notice(self, results: list[dict[str, Any]]) -> str:
        pending = [row["case_id"] for row in results if row["核验状态"] == "待补证"]
        parts = []
        if pending:
            parts.append(f"{'、'.join(pending)} 来源待补证，暂不作已收录依据")
        failed = [row["case_id"] for row in results if row["核验状态"] == "核验不通过"]
        if failed:
            parts.append(f"{'、'.join(failed)} 引用段无法定位到原文版本")
        return "；".join(parts)

    def _store_attempt(
        self, receipt: dict[str, Any] | None, batch_id: str,
        submitted_by: str, attempt: dict[str, Any],
    ) -> dict[str, Any]:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            if receipt is None:
                max_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
                receipt = {
                    "id": max_id,
                    "receipt_id": f"REV-{max_id:04d}",
                    "batch_id": batch_id,
                    "submitted_by": submitted_by,
                    "created_at": attempt["提交时间"],
                    "updated_at": attempt["提交时间"],
                    "latest_attempt": 1,
                    "attempts": [attempt],
                    "suggestion_ids": [],
                    "status": "待补证" if attempt["summary"]["待补证"] else "已复核",
                }
                rows.append(receipt)
            else:
                receipt["attempts"].append(attempt)
                receipt["latest_attempt"] = attempt["attempt_no"]
                receipt["updated_at"] = attempt["提交时间"]
                receipt["status"] = "待补证" if attempt["summary"]["待补证"] else "已复核"
            return receipt

    def _save_receipt(self, receipt: dict[str, Any]) -> None:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            for index, row in enumerate(rows):
                if row.get("receipt_id") == receipt["receipt_id"]:
                    rows[index] = receipt
                    return
            rows.append(receipt)

    # ------------------------------------------------------------ 修正建议
    def _find_suggestion(self, receipt_id: str, attempt_no: int) -> dict | None:
        return next(
            (row for row in store.rows("replacement")
             if row.get("_receipt_id") == receipt_id
             and int(row.get("_attempt_no") or 0) == int(attempt_no or 0)),
            None,
        )

    def _create_suggestion(
        self, receipt: dict[str, Any], attempt: dict[str, Any],
    ) -> dict[str, Any]:
        existing = self._find_suggestion(receipt["receipt_id"], attempt["attempt_no"])
        if existing is not None:
            return existing

        results = attempt["cases"]
        citable = [row for row in results if row.get("可引用")]
        segments = [segment for row in citable for segment in row.get("segments", [])]

        # 按裁判归并：同一裁判多份转录只是一个独立依据。
        basis: list[dict[str, Any]] = []
        for judgment_id in sorted({row["裁判编号"] for row in citable}):
            group = [row for row in citable if row["裁判编号"] == judgment_id]
            group_segments = [segment for row in group for segment in row.get("segments", [])]
            # 同一裁判下重复出现的同一段原文只作一次引用，但保留全部转录出处。
            merged: dict[str, dict[str, Any]] = {}
            for segment in group_segments:
                key = (segment.get("title", ""), segment["segment"])
                if key in merged:
                    merged[key]["case_ids"].append(segment["case_id"])
                    merged[key]["point_ids"].append(segment["point_id"])
                else:
                    merged[key] = {
                        **segment,
                        "case_ids": [segment["case_id"]],
                        "point_ids": [segment["point_id"]],
                    }
            canonical_segments = list(merged.values())
            conclusions = sorted({row["裁判结论"] for row in group if row["裁判结论"]})
            group_polarity = sorted({
                conclusion_polarity(row["裁判结论"]) for row in group
                if conclusion_polarity(row["裁判结论"]) != "未知"
            })
            applies_to = next(
                (segment["applies_to"] for segment in canonical_segments if segment.get("applies_to")),
                "",
            )
            basis.append({
                "裁判编号": judgment_id,
                "案号": group[0].get("alignment", {}).get("案号", ""),
                "法院": group[0].get("alignment", {}).get("法院", ""),
                "案例编号": sorted({row["case_id"] for row in group}),
                "转录编号": sorted({row["转录编号"] for row in group}),
                "实际原文版本": sorted({segment["实际原文版本"] for segment in group_segments}),
                "来源摘要": sorted({segment["来源摘要"] for segment in group_segments}),
                "裁判结论": conclusions,
                "结论极性": group_polarity,
                "适用情形": applies_to,
                "segments": canonical_segments,
                "独立依据": True,
            })

        polarities = {polarity for row in basis for polarity in row["结论极性"]}
        conflict = len(polarities) > 1
        segments = [segment for row in basis for segment in row["segments"]]
        excluded = [{
            "case_id": row["case_id"],
            "裁判编号": row["裁判编号"],
            "理由": row.get("待补证原因") or "未通过核验",
            "状态": row["核验状态"],
        } for row in results if not row.get("可引用")]
        duplicate_notes = [
            f"{row['case_id']}（{row['裁判编号']}）与 {row['重复于']} 为同一裁判的重复转录，"
            f"已并入同一独立依据"
            for row in results if row.get("重复于")
        ]

        applicability_lines = self._applicability_lines(basis) if conflict else []
        correction = self._correction_text(basis, segments, applicability_lines)
        risk_notes = []
        if excluded:
            risk_notes.append(
                "以下案例尚不能作为已收录依据：" + "；".join(
                    f"{item['case_id']}（{item['理由']}）" for item in excluded
                )
            )
        if duplicate_notes:
            risk_notes.append("；".join(duplicate_notes))
        risk_notes.append(
            f"共 {len(basis)} 个独立裁判依据、{len(segments)} 处可引用段，"
            f"均回溯到实际裁判原文版本"
        )

        with store.edit("replacement"):
            rows = store.rows("replacement")
            max_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
            record = {
                "id": max_id,
                "原文摘录": "；".join(
                    "【" + "/".join(segment["case_ids"]) + f"·{'/'.join(segment['point_ids'])}】"
                    + segment["segment"]
                    for segment in segments
                )[:400] or "（本次回执暂无可引用段落）",
                "风险说明": "\n".join(risk_notes),
                "修正方案": correction,
                "增补条款": "；".join(
                    f"依 {segment['judgment_id']}（{segment['实际原文版本']}）{segment['segment']}"
                    for segment in segments
                )[:400],
                "登记编号": f"REPL-{max_id:04d}",
                "负责人": receipt.get("submitted_by", ""),
                "生效版本": _norm((attempt["batch_snapshot"].get("cases") or [{}])[0]
                                 .get("source_version")) or "v1",
                "备注说明": (
                    f"案例复核回执 {receipt['receipt_id']} 第{attempt['attempt_no']}次取证生成\n"
                    f"独立依据：{'、'.join(row['裁判编号'] for row in basis) or '无'}\n"
                    + ("\n".join(duplicate_notes) + "\n" if duplicate_notes else "")
                    + ("待补证未采用：" + "、".join(item["case_id"] for item in excluded) + "\n"
                       if excluded else "")
                    + (f"相反结论并存：{'、'.join(sorted(polarities))}\n" if conflict else "")
                ),
                "status": "草稿",
                "pending": True,
                "abnormal": False,
                "_receipt_id": receipt["receipt_id"],
                "_attempt_no": attempt["attempt_no"],
                "_basis": segments,
                "_basis_judgments": basis,
                "_basis_case_ids": sorted({row["case_id"] for row in citable}),
                "_basis_judgment_ids": sorted({row["裁判编号"] for row in citable}),
                "_excluded_case_ids": [item["case_id"] for item in excluded],
                "_duplicate_case_ids": [row["case_id"] for row in results if row.get("重复于")],
                "_conflict": conflict,
                "_applicability": applicability_lines,
                "_evidence": {
                    "receipt_id": receipt["receipt_id"],
                    "attempt_no": attempt["attempt_no"],
                    "segments": len(segments),
                },
            }
            rows.append(record)
            return record

    def _applicability_lines(self, basis: list[dict[str, Any]]) -> list[str]:
        lines = []
        for row in basis:
            polarity_label = "、".join(row["结论极性"]) or "未知"
            applies = row["适用情形"] or self._default_applicability(row)
            lines.append(
                f"{row['裁判编号']}（{'/'.join(row['裁判结论']) or '结论未记'}，{polarity_label}）：{applies}"
            )
        return lines

    @staticmethod
    def _default_applicability(row: dict[str, Any]) -> str:
        segment_text = "；".join(
            item["segment"] for item in row.get("segments", [])[:2]
        )
        if row.get("结论极性") == ["否定"]:
            return (f"适用于预先免除故意或重大过失责任、且涉及当事人基本义务的情形；"
                    f"该情形下原文认定免责条款不成立（依据：{segment_text[:80]}）")
        if row.get("结论极性") == ["肯定"]:
            return (f"适用于仅免除一般过失责任、约定明确且不存在故意或重大过失的情形；"
                    f"该情形下原文认定免责条款成立（依据：{segment_text[:80]}）")
        return "按该裁判原文所述事实与约定范围适用。"

    @staticmethod
    def _correction_text(
        basis: list[dict[str, Any]],
        segments: list[dict[str, Any]],
        applicability_lines: list[str],
    ) -> str:
        lines = ["按案例复核回执的实际裁判原文，建议条款修正如下："]
        for row in basis:
            lines.append(
                f"· 依据 {row['裁判编号']}（{row['案号'] or '案号未记'}，"
                f"原文版本 {'、'.join(row['实际原文版本']) or '未记'}）："
                + "；".join(
                    f"{item['title'] or item['point_id']}——{item['segment']}"
                    for item in row["segments"]
                )
            )
        if applicability_lines:
            lines.append("两裁判结论相反，不能以提交先后取舍，须分别说明适用情形：")
            lines.extend(f"  - {line}" for line in applicability_lines)
        else:
            lines.append("以上引用段均已在实际裁判原文中逐字定位。")
        return "\n".join(lines)

    # ------------------------------------------------------------ 送审校验
    def validate_suggestion(
        self, suggestion_id: int, point_ids: list[str] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        suggestion = store.find("replacement", suggestion_id)
        if suggestion is None:
            return None, f"建议条目 {suggestion_id} 不存在"
        receipt_id = _norm(suggestion.get("_receipt_id"))
        if not receipt_id:
            return None, "该建议不是由案例复核回执取证生成，不能送审"
        receipt = self.get_receipt(receipt_id)
        if receipt is None:
            return None, f"复核回执 {receipt_id} 不存在"
        attempt = self.get_attempt(receipt, int(suggestion.get("_attempt_no") or 0))
        if attempt is None:
            return None, "回执中找不到建议对应的复核次数"

        case_results = {row["case_id"]: row for row in attempt["cases"]}
        evidence = suggestion.get("_basis", [])
        if point_ids:
            wanted = {_norm(point_id) for point_id in point_ids}
            chosen = [item for item in evidence
                      if f"{item['case_id']}·{item['point_id']}" in wanted
                      or item["point_id"] in wanted
                      or any(point_id in wanted for point_id in item.get("point_ids", []))
                      or any(f"{case_id}·{point_id}" in wanted
                             for case_id in item.get("case_ids", [])
                             for point_id in item.get("point_ids", []))]
            if not chosen:
                return None, "所选修正段在回执中没有获准引用的依据"
            evidence = chosen

        if not evidence:
            return None, "该建议没有可引用的案例段落，不能送审"

        for item in evidence:
            case_ids = item.get("case_ids") or [item.get("case_id")]
            cases = [case_results.get(case_id) for case_id in case_ids]
            no_case = next((case_id for case_id, case in zip(case_ids, cases)
                            if case is None or not case.get("可引用")), None)
            if no_case:
                return None, f"修正段 {no_case} 在回执中并非获准引用"
            point_ids = item.get("point_ids") or [item.get("point_id")]
            for case_id, point_id in zip(case_ids, point_ids):
                case = case_results[case_id]
                point = next(
                    (row for row in case.get("points", [])
                     if row.get("point_id") == point_id),
                    None,
                )
                if point is None or point.get("核验") != "通过":
                    return None, f"修正段 {case_id}·{point_id} 未通过原文核验"
                if item.get("实际原文版本") != case.get("alignment", {}).get("实际原文版本"):
                    return None, "修正段所据原文版本与回执记录不一致"

        if suggestion.get("_conflict") or attempt["summary"].get("相反结论"):
            if not suggestion.get("_applicability"):
                return None, "相反结论并存时，建议必须说明各自适用情形后才能送审"

        pending_in_basis = {
            row["case_id"] for row in attempt["cases"] if not row.get("可引用")
        } & {case_id for item in evidence
             for case_id in (item.get("case_ids") or [item.get("case_id")])}
        if pending_in_basis:
            return None, "待补证案例不能作为送审依据"

        return suggestion, ""

    def submit_suggestion(
        self, suggestion_id: int, point_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        suggestion, error = self.validate_suggestion(suggestion_id, point_ids)
        if suggestion is None:
            return {"ok": False, "message": error, "entry": None}
        if suggestion.get("status") == "已确认":
            return {"ok": True, "message": "该修正建议已送审，未重复生成审批节点",
                    "entry": suggestion}
        from app.services.replacement import ReplacementService

        entry, message = ReplacementService().run_action(suggestion_id, "采纳建议")
        return {"ok": entry is not None,
                "message": message if entry is not None else message,
                "entry": entry}

    # --------------------------------------------------------------- 对比
    def compare_attempts(self, receipt_id: str) -> dict[str, Any]:
        receipt = self.get_receipt(receipt_id)
        if receipt is None:
            return {"ok": False, "message": f"复核回执 {receipt_id} 不存在", "attempts": []}
        rows = []
        for attempt in receipt.get("attempts", []):
            suggestion = self._find_suggestion(receipt_id, int(attempt["attempt_no"]))
            rows.append({
                "attempt_no": attempt["attempt_no"],
                "触发方式": attempt.get("触发方式"),
                "提交时间": attempt.get("提交时间"),
                "summary": attempt.get("summary"),
                "case_results": [{
                    "case_id": row["case_id"],
                    "裁判编号": row["裁判编号"],
                    "核验状态": row["核验状态"],
                    "引用资格": row["引用资格"],
                    "收录状态": row.get("收录状态"),
                } for row in attempt.get("cases", [])],
                "suggestion": {
                    "id": suggestion.get("id") if suggestion else None,
                    "登记编号": suggestion.get("登记编号") if suggestion else None,
                    "basis_case_ids": suggestion.get("_basis_case_ids", []) if suggestion else [],
                    "basis_judgment_ids": suggestion.get("_basis_judgment_ids", []) if suggestion else [],
                    "excluded_case_ids": suggestion.get("_excluded_case_ids", []) if suggestion else [],
                } if suggestion else None,
            })
        return {"ok": True, "receipt_id": receipt_id, "attempts": rows,
                "message": "按复核次数对比各次建议所采用的案例"}


knowledge_review_service = KnowledgeReviewService()
