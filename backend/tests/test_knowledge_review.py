"""案例复核回执：批量核验、同裁判转录、相反结论、待补证与重试。"""
from __future__ import annotations

import os

os.environ["WORKBENCH_DB"] = "runtime/test_workbench.sqlite3"

import pytest

pytestmark = pytest.mark.usefixtures("clean_db")


def _demo():
    from app.services.judgment_registry import demo_batch
    return demo_batch()


def _run(payload):
    from app.services.knowledge_review import knowledge_review_service
    return knowledge_review_service.submit_batch(payload)


def test_same_judgment_transcripts_merge_into_one_basis():
    payload = _demo()
    result = _run(payload)
    assert result["ok"] is True
    suggestion = result["suggestion"]
    assert len(suggestion["_basis_judgment_ids"]) == 2  # JD-001 一份（两条转录）+ JD-002
    assert len(suggestion["_basis_case_ids"]) == 2
    assert "A02" in suggestion["_duplicate_case_ids"]
    assert "A02" in suggestion["_excluded_case_ids"]
    receipt = result["receipt"]
    latest = receipt["attempts"][-1]
    a02 = next(row for row in latest["cases"] if row["case_id"] == "A02")
    assert a02["核验状态"] == "待补证"
    assert a02["可引用"] is False
    assert a02["独立依据"] is False


def test_conflict_not_resolved_by_order_and_needs_applicability():
    payload = _demo()
    result = _run(payload)
    suggestion = result["suggestion"]
    assert suggestion["_conflict"] is True
    assert suggestion["_applicability"]
    assert "适用情形" in suggestion["修正方案"]
    attempt = result["receipt"]["attempts"][0]
    assert attempt["summary"]["相反结论"] is True
    assert set(attempt["summary"]["结论极性"]) == {"肯定", "否定"}


def test_pending_case_not_collected_and_no_source_basis():
    payload = _demo()
    result = _run(payload)
    from app.store import store
    knowledge = store.rows("knowledge")
    collected = [row for row in knowledge if row.get("_judgment_id")]
    # A02 待补证不收录；A01/A03 各收录一次
    assert {row["_transcript_id"] for row in collected} == {"T-001", "T-003"}
    a02 = next(row for row in result["receipt"]["attempts"][0]["cases"]
               if row["case_id"] == "A02")
    assert "待补证" in a02["收录状态"]


def test_duplicate_batch_does_not_recollect():
    payload = _demo()
    first = _run(payload)
    from app.store import store
    before = len([row for row in store.rows("knowledge") if row.get("_judgment_id")])
    second = _run(payload)
    assert second.get("idempotent") is True
    after = len([row for row in store.rows("knowledge") if row.get("_judgment_id")])
    assert after == before
    assert second["receipt"]["receipt_id"] == first["receipt"]["receipt_id"]
    assert len(second["receipt"]["attempts"]) == 1


def test_retry_after_attachment_restored():
    payload = _demo()
    first = _run(payload)
    receipt_id = first["receipt"]["receipt_id"]
    first_suggestion = first["suggestion"]
    assert first_suggestion["_excluded_case_ids"] == ["A02"]

    from app.services.knowledge_review import knowledge_review_service
    retried = knowledge_review_service.retry_batch(receipt_id, {
        "receipt_id": receipt_id,
        "cases": [{"case_id": "A02", "attachment_readable": True, "source_text": None}],
    })
    assert retried["ok"] is True
    assert retried["attempt_no"] == 2
    second_suggestion = retried["suggestion"]
    assert second_suggestion["_excluded_case_ids"] == []
    assert second_suggestion["_basis_case_ids"] == ["A01", "A02", "A03"]
    # 第二次建议仍只有两个独立依据，A02 是 JD-001 的补充转录
    assert second_suggestion["_basis_judgment_ids"] == ["JD-2025-001", "JD-2025-002"]

    compare = knowledge_review_service.compare_attempts(receipt_id)
    assert len(compare["attempts"]) == 2
    assert compare["attempts"][0]["suggestion"]["excluded_case_ids"] == ["A02"]
    assert compare["attempts"][1]["suggestion"]["excluded_case_ids"] == []


def test_segment_not_in_source_rejected():
    payload = _demo()
    for point in payload["cases"][0]["points"]:
        point["segment"] = "原文中不存在的论断"
    result = _run(payload)
    case = result["receipt"]["attempts"][0]["cases"][0]
    assert case["核验状态"] == "核验不通过"
    assert case["可引用"] is False


def test_source_version_traceable():
    payload = _demo()
    payload["cases"][0]["source_version"] = "v2"
    payload["cases"][0]["points"][0]["segment"] = (
        "合同中预先免除一方因故意或者重大过失造成对方财产损失责任的条款，依照民法典第五百零六条应属无效"
    )
    result = _run(payload)
    case = result["receipt"]["attempts"][0]["cases"][0]
    assert case["可引用"] is True
    assert case["alignment"]["实际原文版本"] == "v2"


def test_submit_suggestion_requires_verified_basis():
    payload = _demo()
    result = _run(payload)
    suggestion = result["suggestion"]
    from app.services.knowledge_review import knowledge_review_service
    outcome = knowledge_review_service.submit_suggestion(suggestion["id"])
    assert outcome["ok"] is True
    assert outcome["entry"]["status"] == "已确认"


def test_submit_suggestion_rejects_unverified_points():
    payload = _demo()
    result = _run(payload)
    suggestion = result["suggestion"]
    from app.services.knowledge_review import knowledge_review_service
    returned, message = knowledge_review_service.validate_suggestion(
        suggestion["id"], point_ids=["P9"])
    assert returned is None
    assert "没有获准引用" in message


def test_retry_with_same_evidence_is_idempotent():
    payload = _demo()
    first = _run(payload)
    receipt_id = first["receipt"]["receipt_id"]
    from app.services.knowledge_review import knowledge_review_service
    same = knowledge_review_service.submit_batch({
        "batch_id": payload["batch_id"],
        "cases": payload["cases"],
    })
    assert same["idempotent"] is True
    again = knowledge_review_service.retry_batch(receipt_id, {"cases": [{
        "case_id": "A02", "attachment_readable": True,
    }]})
    assert again["attempt_no"] == 2
    repeat = knowledge_review_service.retry_batch(receipt_id, {"cases": [{
        "case_id": "A02", "attachment_readable": True,
    }]})
    assert repeat.get("idempotent") is True
    assert repeat["attempt_no"] == 2
    assert len(repeat["receipt"]["attempts"]) == 2


def test_mixed_versions_stay_one_basis_with_flag():
    payload = _demo()
    payload["cases"][1]["attachment_readable"] = True
    payload["cases"][1]["source_version"] = "v2"
    payload["cases"][1]["points"] = [{
        "point_id": "P2-2",
        "title": "免责条款应作限缩解释",
        "segment": "责任免除条款涉及当事人基本义务的，应当作限缩解释，不得扩张适用于重大违约情形",
    }]
    result = _run(payload)
    cases = result["receipt"]["attempts"][0]["cases"]
    a02 = next(row for row in cases if row["case_id"] == "A02")
    assert a02["可引用"] is True
    assert "版本不一致" in a02["转录关系"]
    assert len(result["suggestion"]["_basis_judgment_ids"]) == 2
