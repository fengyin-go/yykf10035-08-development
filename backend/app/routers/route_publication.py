"""航线通知撤销处理接口：发布轮次、撤销处理凭证、签派回告与状态切换校验。"""
from __future__ import annotations

import contextlib
from typing import Iterator

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services import SERVICES_EXTRA
from app.services.route_publication import RoutePublicationService
from app.store import store

router = APIRouter(prefix="/api/route-publication", tags=["航线通知撤销"])


def publication() -> RoutePublicationService:
    service = SERVICES_EXTRA.get("route_publication")
    if not isinstance(service, RoutePublicationService):
        raise HTTPException(status_code=500, detail="航线通知撤销服务未注册")
    return service


def _found(result: dict | None, message: str, status_code: int = 404) -> dict:
    if result is None:
        raise HTTPException(status_code=status_code, detail=message)
    return result


class RoundPayload(BaseModel):
    alert_id: int
    channels: list[str] = Field(default_factory=list)
    level: str | None = None
    content: str | None = None
    operator: str = "值班员"


class DeliveryPayload(BaseModel):
    alert_id: int
    round_id: int
    channel: str
    receiver: str = "签派中心"


class ConfirmationPayload(BaseModel):
    alert_id: int
    round_id: int
    channel: str
    action: str = "受理"
    operator: str = "签派席"


class RecallPayload(BaseModel):
    alert_id: int
    round_id: int
    channel: str
    reason: str = ""
    operator: str = "值班员"


class VerifyPayload(BaseModel):
    operator: str = "值班员"


class DecisionPayload(BaseModel):
    decision: str
    opinion: str = ""
    operator: str = "值班班长"


class StatusPayload(BaseModel):
    target: str
    action: str = ""
    operator: str = "值班员"


class EscalationPayload(BaseModel):
    new_level: str
    operator: str = "另一席值班员"


@router.get("/{alert_id}/workspace")
def get_workspace(alert_id: int) -> dict:
    """航线预警页的一次性视窗：轮次、渠道、凭证和可切换性。"""
    service = publication()
    alert = store.find("route_alert", alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail=f"航线预警 {alert_id} 不存在")
    rounds = []
    for round_row in service.rounds_of(alert_id):
        channels = []
        for channel in service.channels_of(round_row["id"]):
            confirm = service.confirmation_of(channel["id"])
            channels.append({**channel, "confirmation": confirm})
        rounds.append({**round_row, "channels": channels})
    alert_view = dict(alert)
    # 未建过发布轮次的历史预警按「未发起」展示，避免把处置状态误读成轮次状态
    alert_view.setdefault("发布轮次", None)
    alert_view.setdefault("当前发布状态", "未发起")
    return {
        "ok": True,
        "alert": alert_view,
        "rounds": rounds,
        "vouchers": service.vouchers_of(alert_id),
        "escalations": service.escalations_of(alert_id),
        "readiness": service.alert_readiness(alert_id),
    }


@router.post("/rounds")
def create_round(payload: RoundPayload) -> dict:
    """发起新一轮发布：只新增本轮的渠道与通知，不动历史轮次。"""
    service = publication()
    round_row, message = service.publish_round(
        payload.alert_id, payload.channels or None, payload.level,
        payload.content, payload.operator,
    )
    if round_row is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "data": round_row,
            "channels": service.channels_of(round_row["id"])}


@router.post("/delivery")
def mark_delivery(payload: DeliveryPayload) -> dict:
    """渠道下发成功（短信/系统通知送达签派中心）。"""
    row, message = publication().mark_delivered(
        payload.alert_id, payload.round_id, payload.channel, payload.receiver)
    if row is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "data": row}


@router.post("/confirmations")
def record_confirmation(payload: ConfirmationPayload) -> dict:
    """签派回告：受理（在途）/ 办结（形成最终回执）。"""
    confirm, message = publication().record_dispatch_confirmation(
        payload.alert_id, payload.round_id, payload.channel,
        payload.action, payload.operator)
    if confirm is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "data": confirm}


@router.get("/{alert_id}/confirmations")
def list_confirmations(alert_id: int) -> dict:
    """该航线仍可继续办理/被冻结的签派确认。"""
    return {"ok": True, "data": publication().pending_confirmations(alert_id)}


@router.get("/{alert_id}/readiness")
def get_readiness(alert_id: int) -> dict:
    """航线预警页切换发布状态的前置校验（按撤销处理凭证）。"""
    readiness = publication().alert_readiness(alert_id)
    if readiness.get("reason", "").endswith("不存在"):
        raise HTTPException(status_code=404, detail=readiness["reason"])
    return {"ok": True, "data": readiness}


@router.post("/{alert_id}/status")
def change_status(alert_id: int, payload: StatusPayload) -> dict:
    """解除预警或按升级申请切换新一轮发布（须先通过凭证校验）。"""
    alert, message = publication().change_alert_status(
        alert_id, payload.target, payload.operator, payload.action)
    if alert is None:
        raise HTTPException(status_code=409, detail=message)
    return {"ok": True, "message": message, "data": alert}


@router.post("/{alert_id}/escalations")
def request_escalation(alert_id: int, payload: EscalationPayload) -> dict:
    """另一席申请升级。撤销未结时只登记申请，不切换发布状态。"""
    entry, message = publication().request_escalation(
        alert_id, payload.new_level, payload.operator)
    if entry is None:
        raise HTTPException(status_code=404, detail=message)
    return {"ok": True, "message": message, "data": entry}


@router.post("/recalls")
def submit_recall(payload: RecallPayload) -> dict:
    """提交撤销申请。重复提交同一轮次同一渠道返回同一张凭证。"""
    voucher, message = publication().submit_recall(
        payload.alert_id, payload.round_id, payload.channel,
        payload.reason, payload.operator)
    if voucher is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "data": voucher}


@router.get("/recalls")
def list_recalls(alert_id: int | None = None) -> dict:
    """撤销处理凭证清单，可按航线过滤。"""
    service = publication()
    rows = (
        service.vouchers_of(alert_id) if alert_id is not None
        else list(store.rows(VOUCHER_TABLE))
    )
    return {"ok": True, "data": rows, "total": len(rows)}


@router.get("/recalls/{voucher_id}")
def get_recall(voucher_id: int) -> dict:
    """单张凭证的处理链（申请、核对、裁定、执行的事件流）。"""
    service = publication()
    voucher = service.get_voucher(voucher_id)
    _found(voucher, f"撤销处理凭证 {voucher_id} 不存在")
    return {"ok": True, "data": voucher, "events": service.events_of(voucher_id)}


@router.post("/recalls/{voucher_id}/verify")
def verify_recall(voucher_id: int, payload: VerifyPayload | None = None) -> dict:
    """按凭证核对本轮本渠道的状态、文案和回执。"""
    voucher, message = publication().verify_voucher(
        voucher_id, (payload or VerifyPayload()).operator)
    if voucher is None:
        raise HTTPException(status_code=409, detail=message)
    return {"ok": True, "message": message, "data": voucher}


@router.post("/recalls/{voucher_id}/resolve")
def resolve_recall(voucher_id: int, payload: DecisionPayload) -> dict:
    """裁定冲突：确认撤销或保留原通知（解冻在途确认）。"""
    voucher, message = publication().resolve_voucher(
        voucher_id, payload.decision, payload.opinion, payload.operator)
    if voucher is None:
        raise HTTPException(status_code=409, detail=message)
    return {"ok": True, "message": message, "data": voucher}


@router.post("/recalls/{voucher_id}/confirm")
def confirm_recall(voucher_id: int, payload: VerifyPayload | None = None) -> dict:
    """核对通过后执行撤销。幂等：已办结凭证重复提交只返回原结果。"""
    voucher, message = publication().confirm_recall(
        voucher_id, (payload or VerifyPayload()).operator)
    if voucher is None:
        raise HTTPException(status_code=409, detail=message)
    return {"ok": True, "message": message, "data": voucher}


@router.get("/{alert_id}/audit")
def get_audit_tables(alert_id: int) -> dict:
    """仅调试用：返回该航线各内部表的原始记录，验证轮次/渠道互不影响。"""
    service = publication()
    rounds = service.rounds_of(alert_id)
    channels = [c for r in rounds for c in service.channels_of(r["id"])]
    confirmations = [
        confirm for confirm in (service.confirmation_of(c["id"]) for c in channels)
        if confirm is not None
    ]
    return {
        "ok": True,
        "tables": {
            "rounds": rounds,
            "channels": channels,
            "confirmations": confirmations,
            "vouchers": service.vouchers_of(alert_id),
            "escalations": service.escalations_of(alert_id),
        },
    }
