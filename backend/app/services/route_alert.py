"""航线预警领域服务：风险评估、升级与趋势分析联动。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RouteAlertService(BaseModuleService):
    MODULE = "route_alert"
    ENTITY = "预警单"
    OPERATION_TERM = "确认发布"
    LIST_FIELDS = ["航线编号", "预警类型", "影响航段", "预警等级", "生效时间", "预计解除", "处置状态", "备注说明"]
    REQUIRED_FIELDS = ["航线编号", "预警类型", "影响航段"]
    STATUS_ORDER = ["草稿", "待确认", "已发布", "已解除"]
    ACTION_RULES = {"确认发布": "已发布", "升级预警": "已发布", "解除预警": "已解除"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """有发布轮次的预警，状态切换必须先过撤销处理凭证校验。"""
        target = self.ACTION_RULES.get(action)
        entry = self.get_entry(entry_id)
        if entry is None or target is None:
            return super().run_action(entry_id, action)

        publication = self._publication()
        if publication is not None and publication.has_publications(entry_id):
            changed, message = publication.change_alert_status(
                entry_id, target, action=action)
            if changed is None:
                return None, message
            return entry, f"{self.ENTITY}已{action}"
        return super().run_action(entry_id, action)

    @staticmethod
    def _publication():
        from app.services import SERVICES_EXTRA

        return SERVICES_EXTRA.get("route_publication")

    def assess_route_risk(
        self, route_id: str, observations: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """根据气象观测数据评估航线风险等级。"""
        if observations is None:
            observations = [
                r for r in store.rows("observation")
                if r.get("status") in ("已审核", "已封存")
            ]
        risks = {
            "低能见度": 0,  # 能见度<1000m
            "强风": 0,       # 风速>15m/s(简化为数值>15)
            "低温": 0,       # 气温<-20℃
            "低气压": 0,     # 气压<900hPa
        }
        for obs in observations:
            try:
                vis = float(obs.get("能见度", 9999))
                if vis < 1000:
                    risks["低能见度"] += 1
            except (ValueError, TypeError):
                pass
            try:
                wind = float(obs.get("风速风向", 0))
                if wind > 15:
                    risks["强风"] += 1
            except (ValueError, TypeError):
                pass
            try:
                temp = float(obs.get("气温", 0))
                if temp < -20:
                    risks["低温"] += 1
            except (ValueError, TypeError):
                pass
            try:
                pressure = float(obs.get("气压", 9999))
                if 0 < pressure < 900:
                    risks["低气压"] += 1
            except (ValueError, TypeError):
                pass
        total_hits = sum(risks.values())
        if total_hits >= 5:
            level = "红色"
        elif total_hits >= 3:
            level = "橙色"
        elif total_hits >= 1:
            level = "黄色"
        else:
            level = "绿色"
        return {
            "route_id": route_id,
            "risk_level": level,
            "risk_factors": {k: v for k, v in risks.items() if v > 0},
            "total_hits": total_hits,
        }

    def escalate_alert_level(self, alert_id: int, new_level: str) -> dict[str, Any] | None:
        """升级已有预警等级。"""
        alert = self.get_entry(alert_id)
        if alert is None:
            return None
        current = alert.get("预警等级", "")
        if current == new_level:
            return {"id": alert_id, "old_level": current, "new_level": new_level, "changed": False}
        alert["预警等级"] = new_level
        alert["备注说明"] = f"原等级{current}升级为{new_level};{alert.get('备注说明','')}"
        # 同步触发通知
        notif_rows = store.rows("notification")
        next_id = max((int(r.get("id", 0)) for r in notif_rows), default=0) + 1
        notif_rows.append({
            "id": next_id,
            "预警内容": f"航线{alert.get('航线编号','')}预警等级由{current}升级为{new_level}",
            "发布范围": "签派中心",
            "发布渠道": "系统通知",
            "发布时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "接收确认": "待确认",
            "撤销条件": "预警解除后撤销",
            "发布状态": "已发布",
            "备注说明": f"升级联动(route_alert#{alert_id})",
            "status": "已发布",
            "pending": False,
            "abnormal": True,
        })
        return {"id": alert_id, "old_level": current, "new_level": new_level, "changed": True}

    def batch_risk_assessment(self, route_ids: list[str]) -> list[dict[str, Any]]:
        """对多条航线执行批量风险评估，返回风险排序结果。"""
        results = [self.assess_route_risk(rid) for rid in route_ids]
        level_order = {"红色": 4, "橙色": 3, "黄色": 2, "绿色": 1}
        results.sort(key=lambda x: level_order.get(x["risk_level"], 0), reverse=True)
        return results