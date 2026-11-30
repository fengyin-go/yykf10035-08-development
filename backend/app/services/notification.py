"""预警发布领域服务：多渠道分发、质量联动与航线预警通知。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class NotificationService(BaseModuleService):
    MODULE = "notification"
    ENTITY = "发布记录"
    OPERATION_TERM = "审核发布"
    LIST_FIELDS = ["预警内容", "发布范围", "发布渠道", "发布时间", "接收确认", "撤销条件", "发布状态", "备注说明"]
    REQUIRED_FIELDS = ["预警内容", "发布范围", "发布渠道"]
    STATUS_ORDER = ["草稿", "待审核", "已发布", "已撤销"]
    ACTION_RULES = {"审核发布": "已发布", "追加接收": "草稿", "撤销发布": "已撤销"}
    NEGATIVE_ACTIONS = ["撤销发布"]

    def publish_by_channel(self, content: str, scope: str, channel: str, source: str = "") -> dict[str, Any]:
        """按渠道发布预警：系统通知、短信、邮件三种渠道。"""
        rows = store.rows(self.MODULE)
        next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {
            "id": next_id,
            "预警内容": content,
            "发布范围": scope,
            "发布渠道": channel,
            "发布时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "接收确认": "已发布" if channel == "系统通知" else "待确认",
            "撤销条件": "条件解除后撤销",
            "发布状态": "已发布",
            "备注说明": source,
            "status": "已发布",
            "pending": False,
            "abnormal": False,
        }
        rows.append(entry)
        return entry

    def broadcast_to_channels(self, content: str, scope: str, channels: list[str] | None = None) -> dict[str, Any]:
        """向多个渠道同步广播同一条预警。返回各渠道发布结果。"""
        if channels is None:
            channels = ["系统通知", "短信", "邮件"]
        results = {}
        for ch in channels:
            entry = self.publish_by_channel(content, scope, ch, source="多播广播")
            results[ch] = {"id": entry["id"], "status": entry["status"]}
        return {"content": content, "channels": results}

    def generate_from_route_alert(self, route_alert_id: int) -> dict[str, Any] | None:
        """从航线预警生成发布通知。

        这里只生成一条普通通知；需要按轮次追踪签派回告、可撤销的发布，
        走 route_publication.publish_round（每轮每渠道一条可追溯记录）。
        """
        alert = store.find("route_alert", route_alert_id)
        if alert is None or alert.get("status") != "已发布":
            return None
        content = f"航线{alert.get('航线编号','')}发布{alert.get('预警等级','')}级预警：{alert.get('预警类型','')}，影响航段{alert.get('影响航段','')}"
        return self.publish_by_channel(
            content=content,
            scope="签派中心",
            channel="系统通知",
            source=f"航线预警联动(route_alert#{route_alert_id})"
        )

    def get_active_alerts(self) -> list[dict[str, Any]]:
        """返回当前所有已发布未撤销的活跃预警。"""
        return [
            r for r in store.rows(self.MODULE)
            if r.get("status") == "已发布"
        ]

    def revoke_by_source(self, source_pattern: str) -> int:
        """根据来源标注批量撤销相关预警。返回撤销数量。

        只处理没有进入航线发布轮次的普通通知；航线预警下的渠道通知必须走
        撤销处理凭证，避免一张凭证之外出现无记录的批量状态改写。
        """
        tracked = {
            str(row.get("通知记录ID"))
            for row in store.rows("_publication_channel")
            if row.get("通知记录ID") is not None
        }
        count = 0
        for r in store.rows(self.MODULE):
            if source_pattern in r.get("备注说明", "") and r.get("status") == "已发布":
                if str(r.get("id")) in tracked:
                    continue
                r["status"] = "已撤销"
                r["发布状态"] = "已撤销"
                r["pending"] = False
                count += 1
        return count