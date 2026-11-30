"""航线通知发布轮次、撤销处理凭证与签派回告领域服务。

业务约束：

* 撤销申请只作用于「本轮发布 + 指定渠道」，同一航线其它轮次、其它渠道的
  在用通知不做任何改动；
* 同一轮次同一渠道重复提交撤销申请只生成一张凭证、只写入一次处理结果；
* 撤销撞上在途的签派确认时，凭证记为「冲突待裁定」，在途确认被冻结，
  裁定之前航线预警不能解除、也不能切换发布轮次；
* 已经办结的渠道在撤销后仍保留提交时的发布文案快照和原轮确认回执；
* 新轮次发布有独立的轮次状态与渠道状态，不受原轮次撤销影响。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

ROUND_TABLE = "_publication_round"
CHANNEL_TABLE = "_publication_channel"
CONFIRM_TABLE = "_dispatch_confirm"
VOUCHER_TABLE = "_recall_voucher"
EVENT_TABLE = "_recall_event"
ESCALATION_TABLE = "_escalation_request"
NOTIFICATION = "notification"
ROUTE_ALERT = "route_alert"

ROUND_FLOW = ["待分发", "分发中", "已发布", "分发失败", "部分撤销", "已撤销", "已结束"]
DEFAULT_CHANNELS = ["短信", "系统通知", "邮件"]
OPEN_VOUCHER_STATES = {"待核对", "冲突待裁定"}
IN_FLIGHT_CONFIRM_STATES = {"已受理", "已冻结"}


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _full_time() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class RoutePublicationService:
    """航线预警的发布轮次、渠道回执和撤销处理凭证。"""

    # ------------------------------------------------------------ 基础查询
    def _next_id(self, table: str) -> int:
        return max((_as_int(row.get("id")) for row in store.rows(table)), default=0) + 1

    def _append(self, table: str, values: dict[str, Any], status: str) -> dict[str, Any]:
        entry = {"id": self._next_id(table)}
        entry.update(values)
        entry["status"] = status
        entry["pending"] = status not in ("已办结", "已撤销", "已拒绝", "已失效", "已结束")
        entry["abnormal"] = status in ("冲突待裁定", "分发失败")
        store.rows(table).append(entry)
        return entry

    def _alert(self, alert_id: int) -> dict[str, Any] | None:
        return store.find(ROUTE_ALERT, _as_int(alert_id))

    def get_round(self, round_id: int) -> dict[str, Any] | None:
        return store.find(ROUND_TABLE, _as_int(round_id))

    def get_voucher(self, voucher_id: int) -> dict[str, Any] | None:
        return store.find(VOUCHER_TABLE, _as_int(voucher_id))

    def get_channel(self, channel_id: int) -> dict[str, Any] | None:
        return store.find(CHANNEL_TABLE, _as_int(channel_id))

    def rounds_of(self, alert_id: int) -> list[dict[str, Any]]:
        return sorted(
            (r for r in store.rows(ROUND_TABLE)
             if _as_int(r.get("航线预警ID")) == _as_int(alert_id)),
            key=lambda r: _as_int(r.get("轮次")),
        )

    def channels_of(self, round_id: int) -> list[dict[str, Any]]:
        return [c for c in store.rows(CHANNEL_TABLE) if _as_int(c.get("轮次ID")) == _as_int(round_id)]

    def vouchers_of(self, alert_id: int) -> list[dict[str, Any]]:
        return [v for v in store.rows(VOUCHER_TABLE)
                if _as_int(v.get("航线预警ID")) == _as_int(alert_id)]

    def escalations_of(self, alert_id: int) -> list[dict[str, Any]]:
        return [e for e in store.rows(ESCALATION_TABLE)
                if _as_int(e.get("航线预警ID")) == _as_int(alert_id)]

    def has_publications(self, alert_id: int) -> bool:
        return bool(self.rounds_of(alert_id))

    def active_round(self, alert_id: int) -> dict[str, Any] | None:
        rounds = self.rounds_of(alert_id)
        for row in reversed(rounds):
            if row.get("是否当前轮次"):
                return row
        return rounds[-1] if rounds else None

    def _confirmation_of(self, channel_id: int) -> dict[str, Any] | None:
        found = [c for c in store.rows(CONFIRM_TABLE)
                 if _as_int(c.get("渠道发布ID")) == _as_int(channel_id)]
        return found[-1] if found else None

    def confirmation_of(self, channel_id: int) -> dict[str, Any] | None:
        """渠道当前的原轮签派确认（对外只读）。"""
        return self._confirmation_of(_as_int(channel_id))

    def _voucher_for(self, round_id: int, channel: str) -> dict[str, Any] | None:
        # 同一轮次同一渠道只认最新一张凭证，历史被拒绝/失效的凭证不参与幂等判断。
        matched = [
            row for row in store.rows(VOUCHER_TABLE)
            if _as_int(row.get("轮次ID")) == _as_int(round_id)
            and row.get("发布渠道") == channel
        ]
        return matched[-1] if matched else None

    def find_channel_by_notification(self, notification_id: int) -> dict[str, Any] | None:
        for row in store.rows(CHANNEL_TABLE):
            if _as_int(row.get("通知记录ID")) == _as_int(notification_id):
                return row
        return None

    def _event(self, voucher_id: int, action: str, detail: str, operator: str = "") -> None:
        store.rows(EVENT_TABLE).append({
            "id": self._next_id(EVENT_TABLE),
            "凭证ID": _as_int(voucher_id),
            "动作": action,
            "处理说明": detail,
            "操作人": operator,
            "记录时间": _full_time(),
            "status": action,
            "pending": False,
            "abnormal": False,
        })

    def events_of(self, voucher_id: int) -> list[dict[str, Any]]:
        return [e for e in store.rows(EVENT_TABLE) if _as_int(e.get("凭证ID")) == _as_int(voucher_id)]

    # ------------------------------------------------------------ 轮次与渠道
    def publish_round(
        self,
        alert_id: int,
        channels: list[str] | None = None,
        level: str | None = None,
        content: str | None = None,
        operator: str = "值班员",
    ) -> tuple[dict[str, Any] | None, str]:
        """为航线预警发起一轮新的多渠道发布。每轮、每渠道各留一条发布与通知记录。"""
        alert = self._alert(alert_id)
        if alert is None:
            return None, f"航线预警 {alert_id} 不存在"
        open_vouchers = [v for v in self.vouchers_of(alert_id)
                         if v.get("处理状态") in OPEN_VOUCHER_STATES]
        if open_vouchers:
            blockers = "、".join(f"#{v['id']}({v.get('处理状态')})" for v in open_vouchers)
            return None, f"撤销凭证未办结，不能发起新一轮发布：{blockers}"
        chosen = [c for c in (channels or DEFAULT_CHANNELS) if c]
        if not chosen:
            return None, "至少需要指定一个发布渠道"
        unknown = [c for c in chosen if c not in DEFAULT_CHANNELS]
        if unknown:
            return None, f"不支持的发布渠道：{'、'.join(unknown)}"

        rounds = self.rounds_of(alert_id)
        round_no = max((_as_int(r.get("轮次")) for r in rounds), default=0) + 1
        for row in rounds:
            row["是否当前轮次"] = False

        snapshot = content or (
            f"航线{alert.get('航线编号', '')}发布{level or alert.get('预警等级', '')}级预警："
            f"{alert.get('预警类型', '')}，影响航段{alert.get('影响航段', '')}"
        )
        round_row = self._append(ROUND_TABLE, {
            "航线预警ID": _as_int(alert_id),
            "航线编号": alert.get("航线编号", ""),
            "轮次": round_no,
            "预警等级": level or alert.get("预警等级", ""),
            "发布文案": snapshot,
            "发布状态": "分发中",
            "是否当前轮次": True,
            "发起人": operator,
            "发起时间": _now(),
            "备注说明": f"第{round_no}轮发布",
        }, "分发中")

        for channel in chosen:
            notification = self._append(NOTIFICATION, {
                "预警内容": snapshot,
                "发布范围": "签派中心",
                "发布渠道": channel,
                "发布时间": _now(),
                "接收确认": "待确认",
                "撤销条件": "本轮本渠道通知可单独撤销",
                "发布状态": "已发布",
                "备注说明": f"航线预警联动(route_alert#{alert_id});发布轮次#{round_no}",
            }, "已发布")
            self._append(CHANNEL_TABLE, {
                "轮次ID": round_row["id"],
                "轮次": round_no,
                "航线预警ID": _as_int(alert_id),
                "通知记录ID": notification["id"],
                "发布渠道": channel,
                "渠道状态": "待发送",
                "签派回告": "未回告",
                "文案快照": snapshot,
                "轮次文案快照": snapshot,
                "发布文案": snapshot,
                "发布时间": _now(),
                "确认人": "",
                "受理时间": "",
                "办结时间": "",
            }, "待发送")

        alert["发布轮次"] = round_no
        alert["当前发布状态"] = "分发中"
        if alert.get("status") in ("草稿", "待确认"):
            alert["status"] = "已发布"
            alert["处置状态"] = "已发布"
            alert["pending"] = False
        return round_row, f"第{round_no}轮发布已创建，渠道：{'、'.join(chosen)}"

    def mark_delivered(
        self, alert_id: int, round_id: int, channel: str, receiver: str = "签派中心"
    ) -> tuple[dict[str, Any] | None, str]:
        """模拟渠道下发成功：短信/系统通知送达接收方。"""
        row, message = self._locate(alert_id, round_id, channel)
        if row is None:
            return None, message
        if row.get("渠道状态") not in ("待发送", "下发中"):
            return None, f"渠道「{channel}」当前为{row.get('渠道状态')}，不能重复送达"
        row["渠道状态"] = "已送达"
        row["签派回告"] = "已送达待签派回告"
        row["status"] = "已送达"
        notification = store.find(NOTIFICATION, _as_int(row.get("通知记录ID")))
        if notification is not None:
            notification["接收确认"] = "已送达"
        round_row = self.get_round(round_id)
        if round_row is not None and all(
            c.get("渠道状态") in ("已送达", "已受理", "已办结", "已冻结", "已撤销")
            for c in self.channels_of(round_row["id"])
        ):
            round_row["发布状态"] = "已发布"
            round_row["status"] = "已发布"
            round_row["pending"] = False
        alert = self._alert(alert_id)
        if alert is not None and round_row is not None and round_row.get("是否当前轮次"):
            alert["当前发布状态"] = round_row.get("发布状态", "已发布")
        return row, f"渠道「{channel}」已送达{receiver}，等待签派回告"

    def record_dispatch_confirmation(
        self,
        alert_id: int,
        round_id: int,
        channel: str,
        action: str = "受理",
        operator: str = "签派席",
    ) -> tuple[dict[str, Any] | None, str]:
        """签派对某渠道的发布回告：先受理，办结时才形成最终回执。"""
        row, message = self._locate(alert_id, round_id, channel)
        if row is None:
            return None, message
        if action not in ("受理", "办结"):
            return None, "签派回告只支持「受理」或「办结」"
        if row.get("渠道状态") == "已撤销":
            return None, f"渠道「{channel}」已撤销，不能再受理或办结原次确认"
        if row.get("渠道状态") == "已冻结":
            return None, f"渠道「{channel}」因撤销凭证冲突被冻结，等待裁定后才能继续办理"

        confirm = self._confirmation_of(row["id"])
        if action == "受理":
            if confirm is not None and confirm.get("确认状态") in ("已受理", "已办结"):
                return confirm, f"渠道「{channel}」签派确认已{confirm.get('确认状态')}，无需重复受理"
            if row.get("渠道状态") not in ("已送达", "已受理"):
                return None, f"渠道「{channel}」当前为{row.get('渠道状态')}，需先送达才能由签派受理"
            if confirm is None:
                confirm = self._append(CONFIRM_TABLE, {
                    "渠道发布ID": row["id"],
                    "轮次ID": round_id,
                    "轮次": row.get("轮次"),
                    "航线预警ID": _as_int(alert_id),
                    "发布渠道": channel,
                    "确认状态": "已受理",
                    "确认人": operator,
                    "受理时间": _now(),
                    "办结时间": "",
                    "回执结果": "已受理，待办结",
                    "文案快照": row.get("文案快照", ""),
                }, "已受理")
            else:
                confirm["确认状态"] = "已受理"
                confirm["status"] = "已受理"
                confirm["pending"] = True
            row["渠道状态"] = "已受理"
            row["签派回告"] = "受理待办结"
            row["确认人"] = operator
            row["受理时间"] = confirm.get("受理时间", _now())
            row["status"] = "已受理"
            notification = store.find(NOTIFICATION, _as_int(row.get("通知记录ID")))
            if notification is not None:
                notification["接收确认"] = "已受理"
            return confirm, f"渠道「{channel}」签派确认已受理，尚未办结"

        # 办结：只有在途的受理可以办结
        if confirm is None or confirm.get("确认状态") != "已受理":
            return None, f"渠道「{channel}」没有在途的签派确认，不能直接办结"
        confirm["确认状态"] = "已办结"
        confirm["status"] = "已办结"
        confirm["pending"] = False
        confirm["办结时间"] = _now()
        confirm["回执结果"] = "签派确认办结，原轮发布有效"
        row["渠道状态"] = "已办结"
        row["签派回告"] = "已办结：原轮确认有效"
        row["办结时间"] = confirm["办结时间"]
        row["status"] = "已办结"
        row["pending"] = False
        notification = store.find(NOTIFICATION, _as_int(row.get("通知记录ID")))
        if notification is not None:
            notification["接收确认"] = "已确认"
        return confirm, f"渠道「{channel}」签派确认已办结"

    def _locate(
        self, alert_id: int, round_id: int, channel: str
    ) -> tuple[dict[str, Any] | None, str]:
        alert = self._alert(alert_id)
        if alert is None:
            return None, f"航线预警 {alert_id} 不存在"
        round_row = self.get_round(round_id)
        if round_row is None or _as_int(round_row.get("航线预警ID")) != _as_int(alert_id):
            return None, f"发布轮次 {round_id} 不属于航线预警 {alert_id}"
        row = next((c for c in self.channels_of(round_row["id"]) if c.get("发布渠道") == channel), None)
        if row is None:
            return None, f"第{round_row.get('轮次')}轮没有渠道「{channel}」"
        return row, ""

    # ------------------------------------------------------------ 撤销处理凭证
    def submit_recall(
        self,
        alert_id: int,
        round_id: int,
        channel: str,
        reason: str = "",
        operator: str = "值班员",
    ) -> tuple[dict[str, Any] | None, str]:
        """提交撤销申请。只锁定本轮次 + 指定渠道，重复提交返回同一张凭证。"""
        row, message = self._locate(alert_id, round_id, channel)
        if row is None:
            return None, message

        existing = self._voucher_for(round_id, channel)
        if existing is not None and existing.get("处理状态") not in ("已拒绝", "已失效"):
            return existing, f"撤销申请已存在（凭证#{existing['id']}，{existing.get('处理状态')}），未重复写入"

        confirm = self._confirmation_of(row["id"])
        in_flight = confirm is not None and confirm.get("确认状态") == "已受理"
        if row.get("渠道状态") == "已撤销":
            state = "已办结"
            conflict = False
            conflict_note = ""
        elif in_flight:
            state = "冲突待裁定"
            conflict = True
            conflict_note = "签派已受理但未办结，撤销与在途确认冲突"
        elif row.get("渠道状态") == "已冻结":
            # 该渠道已因同一航线上一张凭证冻结；同轮同渠道的重复申请上面已原样返回。
            state = "冲突待裁定"
            conflict = True
            conflict_note = "该渠道仍处裁定冻结，撤销需一并裁定"
        else:
            state = "待核对"
            conflict = False
            # 原轮确认已办结的渠道：撤销只撤通知，回执与文案快照原样保留
            conflict_note = (
                "原轮签派确认已办结，撤销仅撤本轮本渠道通知，回执保留"
                if confirm is not None and confirm.get("确认状态") == "已办结"
                else ""
            )

        voucher = self._append(VOUCHER_TABLE, {
            "航线预警ID": _as_int(alert_id),
            "航线编号": self._alert(alert_id).get("航线编号", "") if self._alert(alert_id) else "",
            "轮次ID": _as_int(round_id),
            "轮次": row.get("轮次"),
            "发布渠道": channel,
            "通知记录ID": row.get("通知记录ID"),
            "渠道发布ID": row["id"],
            "申请原因": reason or "条件解除后撤销本轮本渠道通知",
            "处理状态": state,
            "冲突说明": conflict_note,
            "在途确认ID": confirm["id"] if confirm else "",
            "原轮回执": self._confirmation_snapshot(confirm) if confirm else "",
            "文案快照": row.get("文案快照", ""),
            "申请人": operator,
            "申请时间": _now(),
            "裁定人": "",
            "裁定时间": "",
            "裁定意见": "",
        }, state)

        if conflict:
            # 冻结在途确认，防止撤销处理期间签派把原轮办结或重复受理
            if confirm is not None and confirm.get("确认状态") == "已受理":
                confirm["确认状态"] = "已冻结"
                confirm["status"] = "已冻结"
                confirm["pending"] = True
                confirm["冻结原因"] = f"撤销凭证#{voucher['id']}待裁定"
            if row.get("渠道状态") in ("已受理",):
                row["渠道状态"] = "已冻结"
                row["签派回告"] = "原轮确认被冻结，撤销凭证待裁定"
                row["status"] = "已冻结"
            self._event(voucher["id"], "提交撤销", "检测到冲突，凭证转入冲突待裁定，在途确认已冻结", operator)
            return voucher, f"撤销凭证#{voucher['id']}已生成：与在途签派确认冲突，待裁定"

        if state == "已办结":
            self._event(voucher["id"], "提交撤销", "渠道已是撤销状态，凭证直接办结", operator)
            return voucher, f"渠道「{channel}」已是撤销状态，凭证#{voucher['id']}直接办结"

        self._event(voucher["id"], "提交撤销", "撤销凭证已生成，等待按渠道核对", operator)
        return voucher, f"撤销凭证#{voucher['id']}已生成，请核对渠道状态后确认撤销"

    def verify_voucher(
        self, voucher_id: int, operator: str = "值班员"
    ) -> tuple[dict[str, Any] | None, str]:
        """按凭证核对本轮本渠道：渠道、文案、回执逐项对齐后才允许继续。"""
        voucher = self.get_voucher(voucher_id)
        if voucher is None:
            return None, f"撤销处理凭证 {voucher_id} 不存在"
        if voucher.get("处理状态") == "冲突待裁定":
            return None, f"凭证#{voucher_id}处于冲突待裁定，请先裁定再核对"
        if voucher.get("处理状态") in ("已办结", "已拒绝", "已失效"):
            return None, f"凭证#{voucher_id}已{voucher.get('处理状态')}，无需重复核对"

        row = self.get_channel(_as_int(voucher.get("渠道发布ID")))
        if row is None:
            return None, "凭证关联的渠道发布记录不存在"
        if row.get("发布渠道") != voucher.get("发布渠道"):
            return None, "凭证渠道与渠道发布记录不一致，核对不通过"
        if _as_int(row.get("轮次ID")) != _as_int(voucher.get("轮次ID")):
            return None, "凭证轮次与渠道发布记录不一致，核对不通过"

        confirm = self._confirmation_of(row["id"])
        if confirm is not None and confirm.get("确认状态") == "已受理":
            # 提交之后签派才受理：同样按冲突处理
            voucher["处理状态"] = "冲突待裁定"
            voucher["status"] = "冲突待裁定"
            voucher["pending"] = True
            voucher["abnormal"] = True
            voucher["冲突说明"] = "核对时发现签派确认已受理但未办结，撤销与在途确认冲突"
            voucher["在途确认ID"] = confirm["id"]
            voucher["原轮回执"] = self._confirmation_snapshot(confirm)
            confirm["确认状态"] = "已冻结"
            confirm["status"] = "已冻结"
            confirm["冻结原因"] = f"撤销凭证#{voucher_id}待裁定"
            row["渠道状态"] = "已冻结"
            row["status"] = "已冻结"
            row["签派回告"] = "原轮确认被冻结，撤销凭证待裁定"
            self._event(voucher_id, "核对撤销", voucher["冲突说明"], operator)
            return voucher, f"核对发现在途签派确认，凭证#{voucher_id}转入冲突待裁定"

        voucher["处理状态"] = "已核对"
        voucher["status"] = "已核对"
        voucher["pending"] = True
        voucher["核对时间"] = _now()
        voucher["核对结果"] = (
            f"渠道{row.get('发布渠道')}·第{row.get('轮次')}轮；文案一致；"
            f"当前渠道状态{row.get('渠道状态')}；原轮回执：{'有' if confirm else '无'}"
        )
        self._event(voucher_id, "核对撤销", voucher["核对结果"], operator)
        return voucher, f"凭证#{voucher_id}核对通过，可确认撤销"

    def resolve_voucher(
        self,
        voucher_id: int,
        decision: str,
        opinion: str = "",
        operator: str = "值班班长",
    ) -> tuple[dict[str, Any] | None, str]:
        """裁定冲突凭证：确认撤销（撤销本轮本渠道）或保留原通知（维持原轮）。"""
        voucher = self.get_voucher(voucher_id)
        if voucher is None:
            return None, f"撤销处理凭证 {voucher_id} 不存在"
        if voucher.get("处理状态") != "冲突待裁定":
            return None, f"凭证#{voucher_id}当前为{voucher.get('处理状态')}，不需要裁定"
        if decision not in ("确认撤销", "保留原通知"):
            return None, "裁定结果只支持「确认撤销」或「保留原通知」"

        row = self.get_channel(_as_int(voucher.get("渠道发布ID")))
        confirm = self._confirmation_of(row["id"]) if row is not None else None
        voucher["裁定人"] = operator
        voucher["裁定时间"] = _now()
        voucher["裁定意见"] = opinion or decision

        if decision == "确认撤销":
            if confirm is not None and confirm.get("确认状态") == "已冻结":
                confirm["确认状态"] = "已撤销"
                confirm["status"] = "已撤销"
                confirm["pending"] = False
                confirm["办结时间"] = _now()
                confirm["回执结果"] = "撤销裁定生效，原轮确认不再继续办理"
            if row is not None:
                row["渠道状态"] = "已撤销"
                row["status"] = "已撤销"
                row["pending"] = False
                row["签派回告"] = "撤销裁定：原轮确认终止"
                self._sync_notification(row.get("通知记录ID"), "已撤销")
                self._refresh_round(row["轮次ID"])
            voucher["处理状态"] = "已办结"
            voucher["status"] = "已办结"
            voucher["pending"] = False
            voucher["abnormal"] = False
            self._event(voucher_id, "裁定冲突", f"确认撤销：{voucher['裁定意见']}", operator)
            return voucher, f"凭证#{voucher_id}已办结：本轮本渠道通知撤销，原次确认终止"

        # 保留原通知：解冻在途确认，让它继续走办结
        if confirm is not None and confirm.get("确认状态") == "已冻结":
            confirm["确认状态"] = "已受理"
            confirm["status"] = "已受理"
            confirm["pending"] = True
            confirm.pop("冻结原因", None)
        if row is not None:
            row["渠道状态"] = "已受理" if confirm is not None else "已送达"
            row["status"] = row["渠道状态"]
            row["pending"] = True
            row["签派回告"] = "裁定保留原轮通知，签派可继续办结"
        voucher["处理状态"] = "已拒绝"
        voucher["status"] = "已拒绝"
        voucher["pending"] = False
        voucher["abnormal"] = False
        self._event(voucher_id, "裁定冲突", f"保留原通知：{voucher['裁定意见']}", operator)
        return voucher, f"凭证#{voucher_id}裁定保留原通知，原次确认已解冻可继续办理"

    def confirm_recall(
        self, voucher_id: int, operator: str = "值班员"
    ) -> tuple[dict[str, Any] | None, str]:
        """凭证核对通过后执行撤销：只撤本轮本渠道，保留文案与回执快照。"""
        voucher = self.get_voucher(voucher_id)
        if voucher is None:
            return None, f"撤销处理凭证 {voucher_id} 不存在"
        if voucher.get("处理状态") == "冲突待裁定":
            return None, f"凭证#{voucher_id}存在冲突，必须先裁定"
        if voucher.get("处理状态") == "已办结":
            return voucher, f"凭证#{voucher_id}已办结，重复提交不重复写入"
        if voucher.get("处理状态") != "已核对":
            return None, f"凭证#{voucher_id}尚未核对，不能直接确认撤销"

        row = self.get_channel(_as_int(voucher.get("渠道发布ID")))
        if row is None:
            return None, "凭证关联的渠道发布记录不存在"
        confirm = self._confirmation_of(row["id"])
        if confirm is not None and confirm.get("确认状态") == "已受理":
            return None, "发现新的在途签派确认，请重新核对凭证"

        # 原轮确认已办结的，撤销只针对通知本表状态，回执快照保持原样。
        row["渠道状态"] = "已撤销"
        row["status"] = "已撤销"
        row["pending"] = False
        row["签派回告"] = (
            "签派确认已办结，保留原轮回执" if confirm is not None and confirm.get("确认状态") == "已办结"
            else "已撤销：保留原轮文案与回执"
        )
        row["撤销时间"] = _now()
        self._sync_notification(row.get("通知记录ID"), "已撤销")
        self._refresh_round(row["轮次ID"])

        voucher["处理状态"] = "已办结"
        voucher["status"] = "已办结"
        voucher["pending"] = False
        voucher["abnormal"] = False
        voucher["执行人"] = operator
        voucher["执行时间"] = _now()
        self._event(voucher_id, "确认撤销", "本轮本渠道通知已撤销，文案与回执快照保留", operator)
        return voucher, f"凭证#{voucher_id}已办结：本轮「{row.get('发布渠道')}」通知已撤销"

    def _sync_notification(self, notification_id: Any, status: str) -> None:
        notification = store.find(NOTIFICATION, _as_int(notification_id))
        if notification is not None:
            notification["status"] = status
            notification["发布状态"] = status
            notification["pending"] = False

    def _refresh_round(self, round_id: Any) -> None:
        round_row = self.get_round(_as_int(round_id))
        if round_row is None:
            return
        channels = self.channels_of(round_row["id"])
        states = {c.get("渠道状态") for c in channels}
        if states == {"已撤销"}:
            round_row["发布状态"] = "已撤销"
        elif "已撤销" in states:
            round_row["发布状态"] = "部分撤销"
        elif states <= {"已办结", "已送达", "已受理", "已冻结"}:
            round_row["发布状态"] = "已发布"
        round_row["status"] = round_row["发布状态"]
        alert = self._alert(_as_int(round_row.get("航线预警ID")))
        if alert is not None and round_row.get("是否当前轮次"):
            alert["当前发布状态"] = round_row["发布状态"]

    def _confirmation_snapshot(self, confirm: dict[str, Any] | None) -> dict[str, Any]:
        if confirm is None:
            return {}
        return {
            "确认ID": confirm.get("id"),
            "确认状态": confirm.get("确认状态"),
            "确认人": confirm.get("确认人"),
            "受理时间": confirm.get("受理时间"),
            "办结时间": confirm.get("办结时间"),
            "回执结果": confirm.get("回执结果"),
            "文案快照": confirm.get("文案快照"),
        }

    # ------------------------------------------------------------ 升级申请
    def request_escalation(
        self, alert_id: int, new_level: str, operator: str = "另一席值班员"
    ) -> tuple[dict[str, Any] | None, str]:
        """另一席申请升级。有未结撤销凭证时只登记申请，不切换发布状态。"""
        alert = self._alert(alert_id)
        if alert is None:
            return None, f"航线预警 {alert_id} 不存在"
        open_vouchers = [v for v in self.vouchers_of(alert_id)
                         if v.get("处理状态") in OPEN_VOUCHER_STATES]
        blocked = bool(open_vouchers)
        entry = self._append(ESCALATION_TABLE, {
            "航线预警ID": _as_int(alert_id),
            "航线编号": alert.get("航线编号", ""),
            "原等级": alert.get("预警等级", ""),
            "申请等级": new_level,
            "申请状态": "待裁定撤销" if blocked else "已受理",
            "阻塞凭证": "、".join(f"#{v['id']}" for v in open_vouchers),
            "申请人": operator,
            "申请时间": _now(),
            "备注说明": "撤销未结，升级暂不切换发布状态" if blocked else "升级申请已受理",
        }, "待裁定撤销" if blocked else "已受理")
        if blocked:
            return entry, f"升级申请#{entry['id']}已登记，但撤销凭证未结，发布状态暂不切换"
        return entry, f"升级申请#{entry['id']}已受理"

    # ------------------------------------------------------------ 航线预警页校验
    def pending_confirmations(self, alert_id: int) -> list[dict[str, Any]]:
        """列出该航线仍可继续或需要先裁定的签派确认。"""
        results: list[dict[str, Any]] = []
        for round_row in self.rounds_of(alert_id):
            for row in self.channels_of(round_row["id"]):
                confirm = self._confirmation_of(row["id"])
                if confirm is None:
                    continue
                voucher = self._voucher_for(round_row["id"], row.get("发布渠道", ""))
                results.append({
                    "确认ID": confirm["id"],
                    "轮次": round_row.get("轮次"),
                    "发布渠道": row.get("发布渠道"),
                    "确认状态": confirm.get("确认状态"),
                    "可否继续办理": confirm.get("确认状态") == "已受理",
                    "凭证ID": voucher["id"] if voucher else None,
                    "凭证状态": voucher.get("处理状态") if voucher else None,
                    "冻结原因": confirm.get("冻结原因", ""),
                })
        return results

    def alert_readiness(self, alert_id: int) -> dict[str, Any]:
        """航线预警页的发布状态切换前置校验。"""
        alert = self._alert(alert_id)
        if alert is None:
            return {"can_switch": False, "reason": f"航线预警 {alert_id} 不存在"}
        vouchers = self.vouchers_of(alert_id)
        open_vouchers = [v for v in vouchers if v.get("处理状态") in OPEN_VOUCHER_STATES]
        frozen = [c for c in self.pending_confirmations(alert_id) if c.get("确认状态") == "已冻结"]
        blockers: list[str] = []
        if open_vouchers:
            blockers.append("撤销凭证未办结：" + "、".join(f"#{v['id']}({v.get('处理状态')})" for v in open_vouchers))
        if frozen:
            blockers.append("存在被冻结的签派确认：" + "、".join(f"确认#{c['确认ID']}" for c in frozen))
        active = self.active_round(alert_id)
        return {
            "alert_id": _as_int(alert_id),
            "can_switch": not blockers,
            "reason": "；".join(blockers) if blockers else "撤销凭证均已办结，可切换发布状态",
            "current_round": active.get("轮次") if active else None,
            "round_status": active.get("发布状态") if active else alert.get("当前发布状态", ""),
            "open_vouchers": [v["id"] for v in open_vouchers],
            "frozen_confirmations": [c["确认ID"] for c in frozen],
            "confirmations": self.pending_confirmations(alert_id),
        }

    def change_alert_status(
        self,
        alert_id: int,
        target: str,
        operator: str = "值班员",
        action: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        """航线预警发布状态切换：解除前必须先通过撤销凭证校验。"""
        alert = self._alert(alert_id)
        if alert is None:
            return None, f"航线预警 {alert_id} 不存在"
        readiness = self.alert_readiness(alert_id)
        if not readiness["can_switch"]:
            return None, f"航线预警#{alert_id}暂不能切换发布状态：{readiness['reason']}"

        if target == "已解除":
            alert["status"] = "已解除"
            alert["处置状态"] = "已解除"
            alert["pending"] = False
            for round_row in self.rounds_of(alert_id):
                if round_row.get("发布状态") not in ("已撤销",):
                    round_row["发布状态"] = "已结束"
                    round_row["status"] = "已结束"
                    round_row["是否当前轮次"] = False
            alert["当前发布状态"] = "已解除"
            return alert, f"预警单已{action or '解除'}，历史轮次与回执保留"

        if target == "已发布":
            pending = [e for e in self.escalations_of(alert_id) if e.get("申请状态") == "待裁定撤销"]
            if action != "升级预警" and not pending:
                # 普通「确认发布」只切换预警单本身，不额外开新一轮
                alert["status"] = "已发布"
                alert["处置状态"] = "已发布"
                alert["pending"] = False
                return alert, f"预警单已{action or '确认发布'}"
            # 升级申请：只提升等级并开启新一轮，原轮次渠道保持不动
            level = pending[-1].get("申请等级") if pending else alert.get("预警等级", "")
            for request in pending:
                request["申请状态"] = "已受理"
                request["status"] = "已受理"
                request["pending"] = False
            alert["预警等级"] = level or alert.get("预警等级", "")
            alert["status"] = "已发布"
            alert["处置状态"] = "已发布"
            alert["pending"] = False
            round_row, message = self.publish_round(
                alert_id, level=alert["预警等级"], operator=operator,
            )
            if round_row is None:
                return None, message
            alert["发布轮次"] = round_row["轮次"]
            alert["当前发布状态"] = round_row["发布状态"]
            return alert, message

        alert["status"] = target
        alert["pending"] = target != "已解除"
        return alert, f"预警单已切换为{target}"
