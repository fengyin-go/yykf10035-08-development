"""航线通知撤销处理端到端校验：直接调用领域服务，覆盖冲突、幂等与轮次隔离。

运行：backend/.venv/bin/python backend/tests/check_route_publication.py
不依赖 pytest / httpx，只使用标准库和项目内服务。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import SERVICES_EXTRA  # noqa: E402
from app.services.route_publication import RoutePublicationService  # noqa: E402
from app.store import store  # noqa: E402


def fresh() -> RoutePublicationService:
    """每个场景重置内部表，保证相互独立。"""
    for table in ("_publication_round", "_publication_channel", "_dispatch_confirm",
                  "_recall_voucher", "_recall_event", "_escalation_request"):
        store.rows(table).clear()
    alert = store.find("route_alert", 1)
    for key in ("发布轮次", "当前发布状态"):
        alert.pop(key, None)
    alert["status"] = "已发布"
    alert["处置状态"] = "已发布"
    alert["预警等级"] = "橙色"
    return SERVICES_EXTRA["route_publication"]  # type: ignore[return-value]


def channel_of(service: RoutePublicationService, round_id: int, name: str) -> dict:
    return next(c for c in service.channels_of(round_id) if c["发布渠道"] == name)


def main() -> None:
    service = fresh()
    round_row, message = service.publish_round(1, ["短信", "系统通知"])
    assert round_row is not None, message
    rid = round_row["id"]
    assert round_row["轮次"] == 1
    assert service.mark_delivered(1, rid, "短信")[0] is not None
    assert service.mark_delivered(1, rid, "系统通知")[0] is not None

    # 第一轮短信已送达，签派受理但未办结
    confirm, message = service.record_dispatch_confirmation(1, rid, "短信", "受理")
    assert confirm is not None and confirm["确认状态"] == "已受理", message

    # 值班员提交撤销短信：与在途确认冲突
    voucher, message = service.submit_recall(1, rid, "短信")
    assert voucher["处理状态"] == "冲突待裁定", message
    assert service.confirmation_of(voucher["渠道发布ID"])["确认状态"] == "已冻结"
    assert channel_of(service, rid, "短信")["渠道状态"] == "已冻结"

    # 重复提交同一轮次同一渠道：不新增凭证
    again, message = service.submit_recall(1, rid, "短信")
    assert again["id"] == voucher["id"], message
    assert len(service.vouchers_of(1)) == 1

    # 另一席申请升级：只登记，不切换
    escalation, message = service.request_escalation(1, "红色")
    assert escalation["申请状态"] == "待裁定撤销", message
    assert service._alert(1)["预警等级"] == "橙色"
    blocked, message = service.change_alert_status(1, "已发布")
    assert blocked is None, "冲突未裁定时不能切换发布状态"

    # 冲突期间签派不能继续办结原次确认
    blocked_confirm, message = service.record_dispatch_confirmation(1, rid, "短信", "办结")
    assert blocked_confirm is None, message

    # 裁定确认撤销 → 状态切换放行 → 第二轮独立发布
    assert service.resolve_voucher(voucher["id"], "确认撤销")[0] is not None
    assert service.alert_readiness(1)["can_switch"] is True
    alert, message = service.change_alert_status(1, "已发布", action="升级预警")
    assert alert is not None and alert["发布轮次"] == 2, message
    rounds = service.rounds_of(1)
    assert [r["轮次"] for r in rounds] == [1, 2]
    round1, round2 = rounds
    assert round1["发布状态"] == "部分撤销"
    assert channel_of(service, round1["id"], "短信")["渠道状态"] == "已撤销"
    # 同航线同轮另一渠道不受影响
    assert channel_of(service, round1["id"], "系统通知")["渠道状态"] == "已送达"
    notification_id = channel_of(service, round1["id"], "系统通知")["通知记录ID"]
    assert store.find("notification", notification_id)["status"] == "已发布"
    # 第二轮有独立状态
    assert round2["轮次"] == 2 and round2["是否当前轮次"] is True
    assert all(c["渠道状态"] == "待发送" for c in service.channels_of(round2["id"]))
    # 撤销不影响第二轮的通知记录
    assert len(service.channels_of(round2["id"])) == 3

    # 原轮文案与回执快照保留
    assert voucher["文案快照"] == round1["发布文案"]
    assert voucher["原轮回执"]["确认ID"] == confirm["id"]
    assert voucher["原轮回执"]["确认状态"] == "已受理"

    # 撤销已办结渠道：只撤通知，回执保留
    service2 = fresh()
    r2, _ = service2.publish_round(1, ["短信"])
    service2.mark_delivered(1, r2["id"], "短信")
    service2.record_dispatch_confirmation(1, r2["id"], "短信", "受理")
    service2.record_dispatch_confirmation(1, r2["id"], "短信", "办结")
    v2, message = service2.submit_recall(1, r2["id"], "短信")
    assert v2["处理状态"] == "待核对", message
    assert service2.verify_voucher(v2["id"])[0] is not None
    assert service2.confirm_recall(v2["id"])[0] is not None
    final = service2.confirmation_of(v2["渠道发布ID"])
    assert final["确认状态"] == "已办结" and final["回执结果"] == "签派确认办结，原轮发布有效"
    assert v2["原轮回执"]["确认状态"] == "已办结"
    assert service2.confirm_recall(v2["id"])[1].endswith("不重复写入")

    # 保留原通知的裁定：解冻后可继续办结
    service3 = fresh()
    r3, _ = service3.publish_round(1, ["短信"])
    service3.mark_delivered(1, r3["id"], "短信")
    service3.record_dispatch_confirmation(1, r3["id"], "短信", "受理")
    v3, _ = service3.submit_recall(1, r3["id"], "短信")
    assert service3.resolve_voucher(v3["id"], "保留原通知")[0] is not None
    assert service3.confirmation_of(v3["渠道发布ID"])["确认状态"] == "已受理"
    assert service3.record_dispatch_confirmation(1, r3["id"], "短信", "办结")[0] is not None
    assert service3.vouchers_of(1)[0]["处理状态"] == "已拒绝"

    print("航线通知撤销处理校验全部通过")


if __name__ == "__main__":
    main()
