"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.station import StationService
from app.services.observation import ObservationService
from app.services.report import ReportService
from app.services.route_alert import RouteAlertService
from app.services.flight_briefing import FlightBriefingService
from app.services.instrument import InstrumentService
from app.services.calibration import CalibrationService
from app.services.quality import QualityService
from app.services.archive import ArchiveService
from app.services.com_audit import ComAuditService
from app.services.trend_analysis import TrendAnalysisService
from app.services.incident import IncidentService
from app.services.shift_log import ShiftLogService
from app.services.capacity import CapacityService
from app.services.data_sync import DataSyncService
from app.services.notification import NotificationService
from app.services.training import TrainingService
from app.services.regulation import RegulationService
from app.services.integration import IntegrationService
from app.services.review_cycle import ReviewCycleService
from app.services.route_publication import RoutePublicationService

SERVICES: dict[str, BaseModuleService] = {
    "station": StationService(),
    "observation": ObservationService(),
    "report": ReportService(),
    "route_alert": RouteAlertService(),
    "flight_briefing": FlightBriefingService(),
    "instrument": InstrumentService(),
    "calibration": CalibrationService(),
    "quality": QualityService(),
    "archive": ArchiveService(),
    "com_audit": ComAuditService(),
    "trend_analysis": TrendAnalysisService(),
    "incident": IncidentService(),
    "shift_log": ShiftLogService(),
    "capacity": CapacityService(),
    "data_sync": DataSyncService(),
    "notification": NotificationService(),
    "training": TrainingService(),
    "regulation": RegulationService(),
    "integration": IntegrationService(),
    "review_cycle": ReviewCycleService(),
}
# 航线通知发布轮次/撤销凭证服务只挂在 /api/route-publication 下，
# 通过 SERVICES 以字符串键访问，不进入通用 /api/{module} 资源路由。
SERVICES_EXTRA: dict[str, object] = {
    "route_publication": RoutePublicationService(),
}

def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
