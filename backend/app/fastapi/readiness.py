"""Opt-in remediation filters require a current catalog reader."""

from typing import Literal

from fastapi import Depends, Query, Request

from ..application import RequestContext
from ..application.errors import PermissionDeniedError
from ..authorization.core import AuthorizationService
from ..services.system_management_service import system_management_service
from .dependencies import (
    get_authorization_service,
    get_request_context,
    require_authenticated,
    require_permission,
)


def readiness_filter(module: str, permission: str):
    read = require_permission(permission)
    menu_code = "dwm" if module == "data-warehouse" else module

    def dependency(
        request: Request,
        readiness: Literal["incomplete"] | None = Query(default=None),
        context: RequestContext = Depends(get_request_context),
        service: AuthorizationService = Depends(get_authorization_service),
    ) -> dict:
        if readiness is None:
            return {}
        # Selecting individual rows can disclose missing ownership even after redaction.
        require_authenticated(request, context, service)
        read(request, context, service)
        if not any(
            menu["code"] == menu_code and menu["status"] == "enabled"
            and (not menu["adminOnly"] or service.is_admin(context.identity))
            for menu in system_management_service.get_menus()
        ):
            raise PermissionDeniedError("无权限执行此操作。")
        return {"readiness": readiness}

    return dependency
