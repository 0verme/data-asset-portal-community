# Copyright 2025 Jearhe
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import json
import logging
import os
import re
from copy import deepcopy
from time import perf_counter

from sqlalchemy import case, delete, func, insert, or_, select, update

from ..application import AuditActorMixin, actor_aware
from .system_page import navigation_counts, system_counts, system_page
from .push_job_page import job_columns, job_page, job_with_fields
from .common_code_service import (
    CommonCodeCategoryNotFoundError,
    CommonCodeDataSourceError,
    common_code_service,
)
from ..db.facade import database_transaction
from ..db.service import CoreAccess
from ..db.tables import (
    push_change_log,
    push_job,
    push_job_field,
    push_system,
    system_table,
)
from ..settings import get_page_size_limits
from ..utils.service_perf import log_slow_service_call
from ..utils.like_utils import LIKE_ESCAPE_CHAR, escape_like_keyword
from .operation_log_service import (
    OPERATION_TYPE_CREATE,
    OPERATION_TYPE_DELETE,
    OPERATION_TYPE_UPDATE,
    operation_log_service,
)


def _payload_id(payload):
    return str((payload or {}).get("id") or "") if isinstance(payload, dict) else ""


ID_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SYSTEM_ID_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
DEFAULT_SYSTEM_STATUS = {"enabled", "disabled"}
DEFAULT_IMPORTANCE_LEVELS = {"normal", "important"}
DEFAULT_PUSH_PROTOCOLS = {"SFTP", "FTP", "FTPS", "HTTP", "OSS"}
DEFAULT_PUSH_DELIMITERS = {"|", ",", "\\t", ";", "\\u0001"}
DEFAULT_PUSH_ENCODINGS = {"UTF-8", "GBK", "GB2312", "ISO-8859-1"}
DEFAULT_PUSH_FREQ_TYPES = {"T+1", "T+0", "准实时", "每周", "每月"}
DEFAULT_PUSH_DEPTS = set()
DEFAULT_PUSH_AUTH_TYPES = {"密钥认证", "账号密码"}

LOGGER = logging.getLogger(__name__)


class PushSystemNotFoundError(Exception):
    def __init__(self, system_id):
        self.system_id = system_id
        super().__init__(f"未找到下游系统: {system_id}")

    def to_dict(self):
        return {
            "code": "PUSH_SYSTEM_NOT_FOUND",
            "message": f"未找到下游系统: {self.system_id}",
        }


class PushJobNotFoundError(Exception):
    def __init__(self, system_id, job_id):
        self.system_id = system_id
        self.job_id = job_id
        super().__init__(f"未找到推送作业: {system_id}/{job_id}")

    def to_dict(self):
        return {
            "code": "PUSH_JOB_NOT_FOUND",
            "message": f"未找到推送作业: {self.system_id}/{self.job_id}",
        }


class PushSystemAlreadyExistsError(Exception):
    def __init__(self, system_id):
        self.system_id = system_id
        super().__init__(f"下游系统已存在: {system_id}")

    def to_dict(self):
        return {
            "code": "PUSH_SYSTEM_ALREADY_EXISTS",
            "message": f"下游系统已存在: {self.system_id}",
        }


class PushSystemInUseError(Exception):
    def __init__(self, system_id, api_count):
        self.system_id, self.api_count = system_id, api_count
        super().__init__(f"该下游系统仍关联 {api_count} 个 API，无法删除，请先解除关联。")

    def to_dict(self):
        return {"code": "PUSH_SYSTEM_IN_USE", "message": str(self)}


class PushJobAlreadyExistsError(Exception):
    def __init__(self, system_id, job_id):
        self.system_id = system_id
        self.job_id = job_id
        super().__init__(f"推送作业已存在: {system_id}/{job_id}")

    def to_dict(self):
        return {
            "code": "PUSH_JOB_ALREADY_EXISTS",
            "message": f"推送作业已存在: {self.system_id}/{self.job_id}",
        }


class PushValidationError(Exception):
    def __init__(self, details):
        self.details = details
        super().__init__("请求参数校验失败")

    def to_dict(self):
        return {
            "code": "PUSH_VALIDATION_FAILED",
            "message": "请求参数校验失败",
            "details": self.details,
        }


class PushDataSourceError(Exception):
    def __init__(self, message):
        self.message = message
        super().__init__(message)

    def to_dict(self):
        return {
            "code": "PUSH_DATA_SOURCE_ERROR",
            "message": self.message,
        }


class PushService(AuditActorMixin):
    def __init__(self):
        self._db_profile = os.getenv("ASSET_DB_PROFILE", "").strip()
        self._db = CoreAccess(
            profile_getter=lambda: self._db_profile,
            error_factory=PushDataSourceError,
        )

    def _fetch_rows(self, statement):
        return self._db.fetch_rows(statement)

    def _fetch_rows_logged(self, statement, *, purpose, method, page=None, page_size=None, keyword=None):
        started_at = perf_counter()
        try:
            return self._fetch_rows(statement)
        finally:
            log_slow_service_call(
                LOGGER,
                service="PushService",
                method=method,
                purpose=purpose,
                started_at=started_at,
                page=page,
                page_size=page_size,
                keyword=keyword,
            )

    def _execute_statements(self, statements):
        return self._db.execute_statements(statements)

    def _validate_id(self, value, field_name, details, allow_numeric_prefix=False):
        if not isinstance(value, str) or not value.strip():
            details.append({"field": field_name, "message": f"{field_name} 不能为空"})
            return None
        normalized = value.strip()
        pattern = SYSTEM_ID_PATTERN if allow_numeric_prefix else ID_PATTERN
        if not pattern.fullmatch(normalized):
            suffix = "" if allow_numeric_prefix else "，且不能以数字开头"
            details.append(
                {
                    "field": field_name,
                    "message": f"{field_name} 仅支持字母、数字和下划线{suffix}",
                }
            )
            return None
        return normalized

    def _get_allowed_values(self, category_code, fallback):
        try:
            return {value for value in common_code_service.get_item_values(category_code) if value}
        except CommonCodeDataSourceError as error:
            raise PushDataSourceError("业务码表数据源不可用，请稍后重试") from error
        except CommonCodeCategoryNotFoundError:
            return set(fallback)

    def _normalize_job_fields(self, fields, details):
        if not isinstance(fields, list) or not fields:
            details.append({"field": "fields", "message": "fields 至少包含 1 个字段"})
            return []

        names = set()
        normalized_fields = []
        for index, field in enumerate(fields):
            prefix = f"fields[{index}]"
            if not isinstance(field, dict):
                details.append({"field": prefix, "message": "字段项必须为对象"})
                continue

            name = self._validate_id(field.get("name"), f"{prefix}.name", details)
            cn = field.get("cn")
            if not isinstance(cn, str) or not cn.strip():
                details.append({"field": f"{prefix}.cn", "message": "字段中文名不能为空"})

            if name:
                if name in names:
                    details.append({"field": f"{prefix}.name", "message": "同一作业内字段名必须唯一"})
                else:
                    names.add(name)

            normalized_fields.append(
                {
                    "name": name or "",
                    "cn": cn.strip() if isinstance(cn, str) else "",
                    "meaning": (field.get("meaning") or "").strip() if isinstance(field.get("meaning"), str) else "",
                    "src": (field.get("src") or "DWM").strip() if isinstance(field.get("src"), str) else "DWM",
                    "type": (field.get("type") or "string").strip() if isinstance(field.get("type"), str) else "string",
                }
            )

        return normalized_fields

    def _job_options(self):
        return (
            self._get_allowed_values("PUSH_DELIMITER", DEFAULT_PUSH_DELIMITERS),
            self._get_allowed_values("FILE_ENCODING", DEFAULT_PUSH_ENCODINGS),
            self._get_allowed_values("FREQ_TYPE", set()),
        )

    def _normalize_job_payload(self, payload, current_job=None, *, options=None):
        details = []
        if not isinstance(payload, dict):
            raise PushValidationError([{"field": "body", "message": "请求体必须为 JSON 对象"}])

        job_id = self._validate_id(payload.get("id"), "id", details)
        cn = payload.get("cn")
        source_file_name = payload.get("sourceFileName")
        if source_file_name is None:
            source_file_name = payload.get("fileName")
        target_file_name = payload.get("targetFileName")
        if target_file_name is None:
            target_file_name = payload.get("fileName")
        delimiter = (payload.get("delimiter") or "").strip() if isinstance(payload.get("delimiter"), str) else ""
        encoding = (payload.get("encoding") or "").strip() if isinstance(payload.get("encoding"), str) else ""
        freq_type = (payload.get("freqType") or "").strip() if isinstance(payload.get("freqType"), str) else ""
        allowed_delimiters, allowed_encodings, allowed_freq_types = options or self._job_options()
        if not isinstance(cn, str) or not cn.strip():
            details.append({"field": "cn", "message": "作业名称不能为空"})
        if not isinstance(source_file_name, str) or not source_file_name.strip():
            details.append({"field": "sourceFileName", "message": "sourceFileName 不能为空"})

        normalized_source_file_name = source_file_name.strip() if isinstance(source_file_name, str) else ""
        normalized_target_file_name = (
            target_file_name.strip() if isinstance(target_file_name, str) else ""
        ) or normalized_source_file_name
        source_path = payload.get("sourcePath")
        if source_path is None:
            source_path = payload.get("lakePath")
        normalized_source_path = source_path.strip() if isinstance(source_path, str) else ""

        if not normalized_target_file_name:
            details.append({"field": "targetFileName", "message": "目标推送文件名不能为空"})

        if not delimiter:
            details.append({"field": "delimiter", "message": "delimiter 不能为空"})
        elif delimiter not in allowed_delimiters and (current_job or {}).get("delimiter") != delimiter:
            details.append({"field": "delimiter", "message": f"delimiter 不在允许范围内: {delimiter}"})
        if not encoding:
            details.append({"field": "encoding", "message": "encoding 不能为空"})
        elif encoding not in allowed_encodings and (current_job or {}).get("encoding") != encoding:
            details.append({"field": "encoding", "message": f"encoding 不在允许范围内: {encoding}"})
        if not freq_type:
            details.append({"field": "freqType", "message": "freqType 不能为空"})
        elif freq_type not in allowed_freq_types and (current_job or {}).get("freqType") != freq_type:
            details.append({"field": "freqType", "message": f"freqType 不在允许范围内: {freq_type}"})

        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            details.append({"field": "enabled", "message": "enabled 必须为布尔值"})

        normalized_fields = self._normalize_job_fields(payload.get("fields"), details)

        if details:
            raise PushValidationError(details)

        return {
            "id": job_id,
            "cn": cn.strip(),
            "sourcePath": normalized_source_path,
            "sourceFileName": normalized_source_file_name,
            "targetPath": (payload.get("targetPath") or "").strip() if isinstance(payload.get("targetPath"), str) else "",
            "targetFileName": normalized_target_file_name,
            "freq": (payload.get("freq") or "").strip() if isinstance(payload.get("freq"), str) else "",
            "freqType": freq_type,
            "delimiter": delimiter,
            "encoding": encoding,
            "rowCnt": (payload.get("rowCnt") or "").strip() if isinstance(payload.get("rowCnt"), str) else "",
            "enabled": enabled,
            "desc": (payload.get("desc") or "").strip() if isinstance(payload.get("desc"), str) else "",
            "fields": normalized_fields,
        }

    def _normalize_system_payload(self, payload, existing_jobs=None, current_system=None):
        details = []
        if not isinstance(payload, dict):
            raise PushValidationError([{"field": "body", "message": "请求体必须为 JSON 对象"}])

        system_id = self._validate_id(payload.get("id"), "id", details, allow_numeric_prefix=True)
        name = payload.get("name")
        abbr = payload.get("abbr")
        host = payload.get("host")
        protocol = payload.get("protocol")
        auth_type = payload.get("auth")
        status = payload.get("status")
        port = payload.get("port")
        importance_level = payload.get(
            "importanceLevel",
            (current_system or {}).get("importanceLevel", "normal"),
        )
        latest_output_time = payload.get(
            "latestOutputTime",
            (current_system or {}).get("latestOutputTime", ""),
        )
        allowed_status = self._get_allowed_values("SYSTEM_STATUS", DEFAULT_SYSTEM_STATUS)
        allowed_protocols = self._get_allowed_values("PUSH_PROTOCOL", DEFAULT_PUSH_PROTOCOLS)
        allowed_auth_types = self._get_allowed_values("PUSH_AUTH_TYPE", DEFAULT_PUSH_AUTH_TYPES)
        allowed_depts = self._get_allowed_values("UPSTREAM_DEPT", DEFAULT_PUSH_DEPTS)
        protocol_error = None
        auth_error = None
        if not isinstance(protocol, str) or not protocol.strip():
            protocol_error = {"field": "protocol", "message": "protocol 不能为空"}
        elif (
            protocol.strip() not in allowed_protocols
            and protocol.strip() != str((current_system or {}).get("protocol") or "").strip()
        ):
            protocol_error = {"field": "protocol", "message": f"protocol 不在允许范围内: {protocol.strip()}"}
        if not isinstance(auth_type, str) or not auth_type.strip():
            auth_error = {"field": "auth", "message": "auth 不能为空"}
        elif (
            auth_type.strip() not in allowed_auth_types
            and auth_type.strip() != str((current_system or {}).get("auth") or "").strip()
        ):
            auth_error = {"field": "auth", "message": f"auth 不在允许范围内: {auth_type.strip()}"}

        if not isinstance(name, str) or not name.strip():
            details.append({"field": "name", "message": "系统名称不能为空"})
        if not isinstance(abbr, str) or not abbr.strip():
            details.append({"field": "abbr", "message": "系统简称不能为空"})
        if not isinstance(host, str) or not host.strip():
            details.append({"field": "host", "message": "服务器地址不能为空"})
        if protocol_error:
            details.append(protocol_error)
        if auth_error:
            details.append(auth_error)
        dept = (payload.get("dept") or "").strip() if isinstance(payload.get("dept"), str) else ""
        if dept and dept not in allowed_depts and (current_system or {}).get("dept") != dept:
            details.append({"field": "dept", "message": f"dept 不在允许范围内: {dept}"})
        if not isinstance(port, int):
            details.append({"field": "port", "message": "port 必须为整数"})
        if status not in allowed_status:
            details.append({"field": "status", "message": f"status 不在允许范围内: {status}"})
        if importance_level not in DEFAULT_IMPORTANCE_LEVELS:
            details.append(
                {
                    "field": "importanceLevel",
                    "message": f"importanceLevel 不在允许范围内: {importance_level}",
                }
            )
        if not isinstance(latest_output_time, str):
            details.append({"field": "latestOutputTime", "message": "latestOutputTime 必须为字符串"})
            normalized_latest_output_time = ""
        else:
            normalized_latest_output_time = latest_output_time.strip()
            if (
                importance_level == "important"
                and normalized_latest_output_time
                and not TIME_PATTERN.fullmatch(normalized_latest_output_time)
            ):
                details.append(
                    {
                        "field": "latestOutputTime",
                        "message": "latestOutputTime 必须为 HH:mm 24 小时制",
                    }
                )
        if importance_level == "normal":
            normalized_latest_output_time = ""

        jobs_payload = payload.get("jobs", existing_jobs if existing_jobs is not None else [])
        normalized_jobs = []
        if jobs_payload is None:
            jobs_payload = []
        if not isinstance(jobs_payload, list):
            details.append({"field": "jobs", "message": "jobs 必须为数组"})
        else:
            job_ids = set()
            previous = {item["id"]: item for item in (current_system or {}).get("jobs", [])}
            options = self._job_options() if jobs_payload else None
            for index, job in enumerate(jobs_payload):
                try:
                    key = job.get("id") if isinstance(job, dict) else None
                    current_job = previous.get(key) if isinstance(key, str) else None
                    normalized_job = self._normalize_job_payload(job, current_job=current_job, options=options)
                except PushValidationError as error:
                    for item in error.details:
                        details.append(
                            {
                                "field": f"jobs[{index}].{item['field']}",
                                "message": item["message"],
                            }
                        )
                    continue
                if normalized_job["id"] in job_ids:
                    details.append({"field": f"jobs[{index}].id", "message": "同一系统内作业 ID 必须唯一"})
                else:
                    job_ids.add(normalized_job["id"])
                normalized_jobs.append(normalized_job)

        if details:
            raise PushValidationError(details)

        return {
            "id": system_id,
            "name": name.strip(),
            "abbr": abbr.strip().upper(),
            "desc": (payload.get("desc") or "").strip() if isinstance(payload.get("desc"), str) else "",
            "protocol": (payload.get("protocol") or "").strip() if isinstance(payload.get("protocol"), str) else "",
            "host": host.strip(),
            "port": port,
            "account": (payload.get("account") or "").strip() if isinstance(payload.get("account"), str) else "",
            "auth": (payload.get("auth") or "").strip() if isinstance(payload.get("auth"), str) else "",
            "downstreamContact": (
                payload.get("downstreamContact", payload.get("contact")) or ""
            ).strip() if isinstance(payload.get("downstreamContact", payload.get("contact")), str) else "",
            "dataDeveloperContact": (payload.get("dataDeveloperContact") or "").strip()
            if isinstance(payload.get("dataDeveloperContact"), str) else "",
            "dept": dept,
            "status": status,
            "importanceLevel": importance_level,
            "latestOutputTime": normalized_latest_output_time,
            "jobs": normalized_jobs,
        }

    def _find_system_index(self, systems, system_id):
        for index, system in enumerate(systems):
            if system["id"] == system_id:
                return index
        raise PushSystemNotFoundError(system_id)

    def _find_job_index(self, system, job_id):
        for index, job in enumerate(system["jobs"]):
            if job["id"] == job_id:
                return index
        raise PushJobNotFoundError(system["id"], job_id)

    def _get_next_id(self, table, column):
        return self._db.next_pk(table, column)

    def _resolve_paging(self, page=None, page_size=None):
        default_page_size, max_page_size = get_page_size_limits(20)
        try:
            normalized_page = int(page or 1)
        except (TypeError, ValueError):
            normalized_page = 1
        try:
            normalized_page_size = int(page_size or default_page_size)
        except (TypeError, ValueError):
            normalized_page_size = default_page_size
        normalized_page = max(1, normalized_page)
        normalized_page_size = max(1, min(max_page_size, normalized_page_size))
        return normalized_page, normalized_page_size

    @staticmethod
    def _importance_value(table=push_system):
        return func.coalesce(func.nullif(table.c.importance_level_code, ""), "normal")

    def _build_system_where(self, status=None, protocol=None, dept=None, keyword=None,
                            importance_level=None, system_code=None, literal_keyword=False):
        where = [push_system.c.is_deleted == "N"]
        if importance_level:
            where.append(self._importance_value() == importance_level)
        if system_code is not None:
            where.append(push_system.c.system_code == system_code)
        if status:
            where.append(push_system.c.status_code == status)
        if protocol:
            where.append(push_system.c.protocol_type == protocol)
        if dept:
            where.append(push_system.c.dept_name == dept)
        normalized_keyword = str(keyword or "").strip().lower()
        if normalized_keyword:
            like = f"%{escape_like_keyword(normalized_keyword) if literal_keyword else normalized_keyword}%"
            escape = LIKE_ESCAPE_CHAR if literal_keyword else None
            system_searchable = (
                push_system.c.system_code,
                push_system.c.system_name,
                push_system.c.system_abbr,
                push_system.c.dept_name,
                push_system.c.system_desc,
            )
            job_searchable = (
                push_job.c.job_code,
                push_job.c.job_name,
                push_job.c.source_file_name,
                push_job.c.target_file_name,
                push_job.c.job_desc,
            )
            job_match = select(1).select_from(push_job).where(
                push_job.c.system_id == push_system.c.system_id,
                push_job.c.is_deleted == "N",
                or_(*(func.lower(func.coalesce(column, "")).like(like, escape=escape) for column in job_searchable)),
            ).exists()
            where.append(
                or_(
                    *(func.lower(func.coalesce(column, "")).like(like, escape=escape) for column in system_searchable),
                    job_match,
                )
            )
        return where

    def _load_system_rows(self, status=None, protocol=None, dept=None, keyword=None, page=None, page_size=None):
        paginate = page is not None or page_size is not None
        page, page_size = self._resolve_paging(page=page, page_size=page_size)
        offset = (page - 1) * page_size
        statement = (
            select(
                push_system.c.system_id,
                push_system.c.system_code,
                push_system.c.system_name,
                push_system.c.system_abbr,
                push_system.c.protocol_type,
                push_system.c.host_name,
                push_system.c.port_no,
                push_system.c.account_name,
                push_system.c.auth_type,
                push_system.c.contact_name,
                push_system.c.data_developer_contact_name,
                push_system.c.dept_name,
                push_system.c.system_desc,
                push_system.c.status_code,
                push_system.c.importance_level_code,
                push_system.c.latest_output_time,
                push_system.c.job_count,
                push_system.c.created_at,
                push_system.c.updated_at,
            )
            .where(*self._build_system_where(status=status, protocol=protocol, dept=dept, keyword=keyword))
            .order_by(push_system.c.system_code)
        )
        if paginate:
            statement = statement.limit(page_size).offset(offset)
        return self._fetch_rows_logged(
            statement,
            purpose="push system list",
            method="_load_system_rows",
            page=page,
            page_size=page_size,
            keyword=keyword,
        )

    def _load_job_rows(self, system_ids):
        if not system_ids:
            return {}
        normalized_ids = [int(system_id) for system_id in system_ids]
        statement = (
            select(*job_columns(admin=True))
            .where(
                push_job.c.is_deleted == "N",
                push_job.c.system_id.in_(normalized_ids),
            )
            .order_by(push_job.c.system_id, push_job.c.created_at.desc(), push_job.c.job_code)
        )
        rows = self._fetch_rows_logged(statement, purpose="push job list", method="_load_job_rows")
        grouped = {}
        for row in rows:
            grouped.setdefault(int(row["system_id"]), []).append(row)
        return grouped

    def _load_field_rows(self, job_ids):
        if not job_ids:
            return {}
        normalized_ids = [int(job_id) for job_id in job_ids]
        statement = (
            select(
                push_job_field.c.field_id,
                push_job_field.c.job_id,
                push_job_field.c.field_name,
                push_job_field.c.field_cn_name,
                push_job_field.c.field_order,
                push_job_field.c.source_code,
                push_job_field.c.data_type,
                push_job_field.c.field_meaning,
            )
            .where(
                push_job_field.c.is_deleted == "N",
                push_job_field.c.job_id.in_(normalized_ids),
            )
            .order_by(
                push_job_field.c.job_id,
                push_job_field.c.field_order,
                push_job_field.c.field_name,
            )
        )
        rows = self._fetch_rows_logged(statement, purpose="push job field list", method="_load_field_rows")
        grouped = {}
        for row in rows:
            grouped.setdefault(int(row["job_id"]), []).append(self._to_field(row))
        return grouped

    @staticmethod
    def _to_field(row):
        return {
            "name": row["field_name"],
            "cn": row["field_cn_name"] or row["field_name"],
            "meaning": row.get("field_meaning") or "",
            "src": row.get("source_code") or "DWM",
            "type": row.get("data_type") or "string",
        }

    def _to_job(self, row, fields):
        return {
            "id": row["job_code"],
            "cn": row["job_name"],
            "sourcePath": row.get("source_path") or "",
            "sourceFileName": row.get("source_file_name") or row.get("target_file_name") or "",
            "targetPath": row.get("target_path") or "",
            "targetFileName": row.get("target_file_name") or row.get("source_file_name") or "",
            "freq": row.get("freq_desc") or "",
            "freqType": row.get("freq_type") or "",
            "delimiter": row.get("delimiter_code") or "",
            "encoding": row.get("encoding_type") or "",
            "rowCnt": row.get("row_count_desc") or "",
            "enabled": str(row.get("enabled_flag") or "").upper() == "Y",
            "desc": row.get("job_desc") or "",
            "fields": deepcopy(fields),
        }

    def _to_system(self, row, jobs):
        return {
            "systemId": int(row["system_id"]) if row.get("system_id") is not None else None,
            "id": row["system_code"],
            "name": row["system_name"],
            "abbr": row["system_abbr"],
            "desc": row.get("system_desc") or "",
            "protocol": row["protocol_type"],
            "host": row["host_name"],
            "port": int(row["port_no"]),
            "account": row.get("account_name") or "",
            "auth": row.get("auth_type") or "",
            "downstreamContact": row.get("contact_name") or "",
            "dataDeveloperContact": row.get("data_developer_contact_name") or "",
            "dept": row.get("dept_name") or "",
            "status": row["status_code"],
            "importanceLevel": row.get("importance_level_code") or "normal",
            "latestOutputTime": row.get("latest_output_time") or "",
            "jobs": deepcopy(jobs),
        }

    def _to_public_job(self, row, fields):
        return {
            "id": row["job_code"],
            "cn": row["job_name"],
            "sourceFileName": row.get("source_file_name") or row.get("target_file_name") or "",
            "targetFileName": row.get("target_file_name") or row.get("source_file_name") or "",
            "freq": row.get("freq_desc") or "",
            "freqType": row.get("freq_type") or "",
            "enabled": str(row.get("enabled_flag") or "").upper() == "Y",
            "desc": row.get("job_desc") or "",
            "fields": deepcopy(fields),
        }

    def _to_public_system(self, row, jobs):
        return {
            "systemId": int(row["system_id"]) if row.get("system_id") is not None else None,
            "id": row["system_code"],
            "name": row["system_name"],
            "abbr": row["system_abbr"],
            "desc": row.get("system_desc") or "",
            "protocol": row["protocol_type"],
            "downstreamContact": row.get("contact_name") or "",
            "dataDeveloperContact": row.get("data_developer_contact_name") or "",
            "dept": row.get("dept_name") or "",
            "status": row["status_code"],
            "importanceLevel": row.get("importance_level_code") or "normal",
            "latestOutputTime": row.get("latest_output_time") or "",
            "jobs": deepcopy(jobs),
        }

    def _load_public_job_rows(self, system_ids):
        if not system_ids:
            return {}
        normalized_ids = [int(system_id) for system_id in system_ids]
        statement = (
            select(*job_columns(admin=False))
            .where(
                push_job.c.is_deleted == "N",
                push_job.c.system_id.in_(normalized_ids),
            )
            .order_by(push_job.c.system_id, push_job.c.created_at.desc(), push_job.c.job_code)
        )
        rows = self._fetch_rows_logged(
            statement,
            purpose="public push job list",
            method="_load_public_job_rows",
        )
        fields_by_job = self._load_field_rows([row["job_id"] for row in rows])
        grouped = {}
        for row in rows:
            job = self._to_public_job(
                row,
                fields_by_job.get(int(row["job_id"]), []),
            )
            grouped.setdefault(int(row["system_id"]), []).append(job)
        return grouped

    @staticmethod
    def _public_system_columns():
        return (
            push_system.c.system_id, push_system.c.system_code, push_system.c.system_name,
            push_system.c.system_abbr, push_system.c.protocol_type, push_system.c.contact_name,
            push_system.c.data_developer_contact_name, push_system.c.dept_name, push_system.c.system_desc,
            push_system.c.status_code, push_system.c.importance_level_code, push_system.c.latest_output_time,
        )

    def _load_public_system_rows(self, status=None, protocol=None, dept=None, keyword=None, page=None, page_size=None,
                                 importance_level=None, system_code=None):
        paginate = page is not None or page_size is not None
        page, page_size = self._resolve_paging(page=page, page_size=page_size)
        offset = (page - 1) * page_size
        statement = (
            select(*self._public_system_columns())
            .where(*self._build_system_where(
                status=status, protocol=protocol, dept=dept, keyword=keyword,
                importance_level=importance_level, system_code=system_code,
            ))
            .order_by(push_system.c.system_code, push_system.c.system_id)
        )
        if paginate:
            statement = statement.limit(page_size).offset(offset)
        return self._fetch_rows_logged(
            statement,
            purpose="public push system list",
            method="_load_public_system_rows",
            page=page,
            page_size=page_size,
            keyword=keyword,
        )

    def _load_public_systems(self, **filters):
        rows = self._load_public_system_rows(**filters)
        jobs_by_system = self._load_public_job_rows([row["system_id"] for row in rows])
        return [self._to_public_system(row, jobs_by_system.get(int(row["system_id"]), [])) for row in rows]

    def _load_db_systems(self, status=None, protocol=None, dept=None, keyword=None, page=None, page_size=None):
        system_rows = self._load_system_rows(
            status=status,
            protocol=protocol,
            dept=dept,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
        jobs_by_system = self._load_job_rows([row["system_id"] for row in system_rows])
        job_rows = [job for jobs in jobs_by_system.values() for job in jobs]
        fields_by_job = self._load_field_rows([row["job_id"] for row in job_rows])

        systems = []
        for row in system_rows:
            jobs = [
                self._to_job(job_row, fields_by_job.get(int(job_row["job_id"]), []))
                for job_row in jobs_by_system.get(int(row["system_id"]), [])
            ]
            systems.append(self._to_system(row, jobs))
        return systems

    def _system_detail_select(self, system_code, *, public, count_jobs=False):
        columns = list(self._public_system_columns())
        if not public:
            columns.extend((
                push_system.c.master_system_id, push_system.c.host_name, push_system.c.port_no,
                push_system.c.account_name, push_system.c.auth_type,
            ))
        if count_jobs:
            columns.append(select(func.count()).select_from(push_job).where(
                push_job.c.system_id == push_system.c.system_id, push_job.c.is_deleted == "N",
            ).scalar_subquery().label("live_job_count"))
        return (
            select(*columns)
            .where(
                push_system.c.is_deleted == "N",
                push_system.c.system_code == system_code,
            )
            .limit(1)
        )

    def _get_db_system_detail_row(self, system_code, *, public=False, for_update=False):
        statement = self._system_detail_select(system_code, public=public)
        rows = self._fetch_rows_logged(
            self._db.for_update(statement) if for_update else statement,
            purpose="push system detail row",
            method="_get_db_system_detail_row",
        )
        if not rows or (public and rows[0]["system_code"] != system_code):
            raise PushSystemNotFoundError(system_code)
        return rows[0]

    def _get_db_system_detail(self, system_code, *, row=None):
        row = row or self._get_db_system_detail_row(system_code)
        jobs_by_system = self._load_job_rows([row["system_id"]])
        job_rows = jobs_by_system.get(int(row["system_id"]), [])
        fields_by_job = self._load_field_rows([job["job_id"] for job in job_rows])
        jobs = [self._to_job(job_row, fields_by_job.get(int(job_row["job_id"]), [])) for job_row in job_rows]
        return self._to_system(row, jobs)

    def _get_public_system_detail(self, system_code):
        systems = self._load_public_systems(system_code=system_code)
        system = next((item for item in systems if item["id"] == system_code), None)
        if not system:
            raise PushSystemNotFoundError(system_code)
        return system

    def _get_db_job_row(self, system_id, job_code, system_code, *, admin):
        rows = self._fetch_rows_logged(
            select(*job_columns(admin=admin)).where(
                push_job.c.system_id == system_id, push_job.c.is_deleted == "N", push_job.c.job_code == job_code,
            ).limit(1), purpose="single push job", method="_get_db_job_row",
        )
        # MySQL may compare codes case-insensitively. Routing used to match
        # the exact identifier within the selected system's complete payload.
        if not rows or rows[0]["job_code"] != job_code:
            raise PushJobNotFoundError(system_code, job_code)
        return rows[0]

    def _job_detail(self, row, *, admin):
        job_pk = int(row["job_id"])
        fields = self._load_field_rows([job_pk]).get(job_pk, [])
        return self._to_job(row, fields) if admin else self._to_public_job(row, fields)

    def get_push_system_view(self, system_code, view, *, admin=False, job_id=None, keyword=None,
                             page=None, page_size=None, profile="strict"):
        if view not in (("summary", "job") if admin else ("summary", "job", "jobs")):
            raise PushValidationError([{"field": "view", "message": "不支持的推送视图"}])
        if view == "job" and not job_id:
            raise PushValidationError([{"field": "jobId", "message": "jobId 不能为空"}])

        term = str(keyword or "").strip().lower()
        statement = self._system_detail_select(
            system_code, public=not admin, count_jobs=view != "jobs" or bool(term),
        )
        if view == "jobs":
            page, page_size = self._resolve_paging(page, page_size)
            statement = job_page(statement.cte("selected_system"), page, page_size, term, profile)
        elif view == "job":
            statement = job_with_fields(statement.cte("selected_system"), job_id, admin=admin)

        purpose = {"summary": "push system summary", "job": "single push job", "jobs": "push job page"}[view]
        with database_transaction():
            rows = self._fetch_rows_logged(
                statement, purpose=purpose, method="get_push_system_view", page=page, page_size=page_size,
            )
        if not rows or rows[0]["system_code"] != system_code:
            raise PushSystemNotFoundError(system_code)
        row = rows[0]
        result = self._to_system(row, []) if admin else self._to_public_system(row, [])
        if view == "jobs":
            result.update(page=page, pageSize=page_size, total=int(row["filtered_total"]),
                          jobs=[self._to_public_job(job, []) for job in rows[1:]])
        elif view == "job":
            if row["job_code"] != job_id:
                raise PushJobNotFoundError(system_code, job_id)
            fields = [self._to_field(field) for field in rows[1:]]
            result["jobs"] = [self._to_job(row, fields) if admin else self._to_public_job(row, fields)]
        result["jobCount"] = int(row["live_job_count"] if "live_job_count" in row else row["filtered_total"])
        return result

    def system_id_exists(self, system_code, exclude_code=None):
        """Advisory preflight only. Writes still validate ownership and uniqueness."""
        details = []
        code = self._validate_id(system_code, "systemId", details, allow_numeric_prefix=True)
        if details:
            raise PushValidationError(details)
        statement = select(push_system.c.system_id).where(
            push_system.c.is_deleted == "N", push_system.c.system_code == code,
        )
        if exclude_code:
            statement = statement.where(push_system.c.system_code != exclude_code)
        return bool(self._fetch_rows_logged(
            statement.limit(1), purpose="push system id probe", method="system_id_exists",
        ))

    def _ensure_db_system_absent(self, system_code, exclude_system_id=None):
        statement = (
            select(push_system.c.system_id)
            .where(
                push_system.c.is_deleted == "N",
                push_system.c.system_code == system_code,
            )
            .limit(1)
        )
        rows = self._fetch_rows_logged(
            statement,
            purpose="push system uniqueness check",
            method="_ensure_db_system_absent",
        )
        if not rows:
            return
        if exclude_system_id is not None and int(rows[0]["system_id"]) == int(exclude_system_id):
            return
        raise PushSystemAlreadyExistsError(system_code)

    def _ensure_db_job_absent(self, system_id, job_code, system_code, exclude_job_id=None):
        # The unique key covers deleted jobs too, with the database's collation.
        query = select(push_job.c.job_id).where(
            push_job.c.system_id == system_id, push_job.c.job_code == job_code,
        )
        if exclude_job_id is not None:
            query = query.where(push_job.c.job_id != exclude_job_id)
        if self._fetch_rows(query.limit(1)):
            raise PushJobAlreadyExistsError(system_code, job_code)

    def _job_values(self, job):
        return dict(
            job_code=job["id"], job_name=job["cn"], source_path=job["sourcePath"],
            source_file_name=job["sourceFileName"], target_path=job["targetPath"],
            target_file_name=job["targetFileName"], freq_desc=job["freq"], freq_type=job["freqType"],
            delimiter_code=job["delimiter"], encoding_type=job["encoding"], row_count_desc=job["rowCnt"],
            enabled_flag="Y" if job["enabled"] else "N", job_desc=job["desc"],
            field_count=len(job["fields"]), updated_by=self._default_operator,
        )

    def _field_rows(self, keyed_jobs):
        # All jobs in a replacement are staged before the first INSERT. Allocate
        # one contiguous range, otherwise each job would restart at the same MAX.
        field_id = self._get_next_id(push_job_field, push_job_field.c.field_id)
        rows = []
        for job_id, job in keyed_jobs:
            for order, field in enumerate(job["fields"], start=1):
                rows.append(dict(
                    field_id=field_id, job_id=job_id, field_name=field["name"], field_cn_name=field["cn"],
                    field_order=order, source_code=field.get("src"), data_type=field["type"],
                    field_meaning=field.get("meaning"), created_by=self._default_operator,
                    updated_by=self._default_operator,
                ))
                field_id += 1
        return rows

    def _job_batch(self, system_id, jobs):
        if not jobs:
            return [], []
        first = self._get_next_id(push_job, push_job.c.job_id)
        rows = [
            dict(job_id=key, system_id=system_id, created_by=self._default_operator, **self._job_values(job))
            for key, job in enumerate(jobs, start=first)
        ]
        return rows, self._field_rows(enumerate(jobs, start=first))

    def _write_job_batch(self, jobs, fields):
        for table, values in ((push_job, jobs), (push_job_field, fields)):
            for start in range(0, len(values), 500):
                self._db.insert_rows(table, values[start:start + 500])

    def _insert_change_log(self, system_id, job_id, object_type, object_code, change_type, summary, before_data, after_data):
        change_id = self._get_next_id(push_change_log, push_change_log.c.change_id)
        before_json = json.dumps(before_data, ensure_ascii=False) if before_data is not None else None
        after_json = json.dumps(after_data, ensure_ascii=False) if after_data is not None else None
        return insert(push_change_log).values(
            change_id=change_id,
            system_id=system_id,
            job_id=job_id,
            object_type=object_type,
            object_code=object_code,
            change_type=change_type,
            change_summary=summary,
            before_json=before_json,
            after_json=after_json,
            operator_name=self._default_operator,
        )

    def _refresh_system_job_count_statement(self, system_id):
        job_count = (
            select(func.count())
            .select_from(push_job)
            .where(
                push_job.c.system_id == int(system_id),
                push_job.c.is_deleted == "N",
            )
            .scalar_subquery()
        )
        return (
            update(push_system)
            .where(push_system.c.system_id == int(system_id))
            .values(
                job_count=job_count,
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            )
        )

    def _delete_db_jobs_statements(self, system_id):
        job_ids = select(push_job.c.job_id).where(push_job.c.system_id == system_id)
        return [
            delete(push_job_field).where(push_job_field.c.job_id.in_(job_ids)),
            delete(push_job).where(push_job.c.system_id == int(system_id)),
        ]

    def _system_page_order(self, sort_key=None, sort_direction=None, table=push_system):
        column = {
            "id": table.c.system_code,
            "name": table.c.system_name,
            "protocol": table.c.protocol_type,
            "dept": table.c.dept_name,
            "importanceLevel": case((self._importance_value(table) == "important", 0), else_=1),
        }.get(sort_key, case((self._importance_value(table) == "important", 0), else_=1))
        primary = column.desc() if sort_direction == "desc" else column.asc()
        return primary, table.c.system_code.asc(), table.c.system_id.asc()

    @staticmethod
    def _push_facets(buckets):
        facets = {"status": {}, "protocol": {}, "dept": {}, "importanceLevel": {}}
        summary_fields = (("status", "status_code"), ("protocol", "protocol_type"),
                          ("importanceLevel", "importance_level"))
        for row in buckets:
            count = int(row["total"])
            fields = summary_fields if int(row["is_summary"]) else (("dept", "dept_name"),)
            for key, field in fields:
                value = row.get(field) or ""
                if value:
                    facets[key][value] = facets[key].get(value, 0) + count
        return facets

    def get_push_navigation(self):
        dimensions = (push_system.c.status_code, push_system.c.protocol_type, push_system.c.importance_level_code)
        with database_transaction():
            rows = self._fetch_rows_logged(
                navigation_counts(
                    self._db.profile(), push_system, dimensions,
                    (*dimensions[:2], self._importance_value().label("importance_level")),
                ),
                purpose="push navigation facets", method="get_push_navigation",
            )
        facets = self._push_facets(rows)
        del facets["dept"]
        return {"facets": facets, "stats": {"systemCount": sum(int(row["total"]) for row in rows)}}

    def get_push_system_page(self, status=None, protocol=None, dept=None, keyword=None, page=None, page_size=None,
                             importance_level=None, sort_key=None, sort_direction=None, include_system_ids=True):
        """Lightweight explicit page; legacy unpaged consumers keep jobs/fields."""
        page, page_size = self._resolve_paging(page, page_size)
        with database_transaction():
            filters = self._build_system_where(
                status=status, protocol=protocol, dept=dept, keyword=keyword,
                importance_level=importance_level, literal_keyword=True,
            )
            parents = system_page(
                select(*self._public_system_columns()).order_by(*self._system_page_order(sort_key, sort_direction)),
                filters, keyword=keyword, page=page, page_size=page_size,
            ).subquery("system_page")
            # Correlate only after the offset. The outer ORDER BY is essential:
            # the derived table's ordering alone is not a result-order contract.
            job_count = select(func.count()).select_from(push_job).where(
                push_job.c.system_id == parents.c.system_id, push_job.c.is_deleted == "N",
            ).scalar_subquery()
            rows = self._fetch_rows_logged(
                select(parents, job_count.label("live_job_count"))
                .order_by(*self._system_page_order(sort_key, sort_direction, parents)),
                purpose="push system page", method="get_push_system_page", page=page, page_size=page_size,
            )
            items = [dict(self._to_public_system(row, []), jobCount=int(row["live_job_count"])) for row in rows]
            dimensions = (push_system.c.status_code, push_system.c.protocol_type, push_system.c.importance_level_code)
            buckets, system_count, total = system_counts(
                self._db.profile(), push_system, dimensions,
                projections=(*dimensions[:2], self._importance_value().label("importance_level")),
                filters=filters, keyword=keyword, page=page, rows=rows,
                fetch=lambda stmt, purpose: self._fetch_rows_logged(
                    stmt, purpose=f"push {purpose}", method="get_push_system_page",
                ),
            )
            facets = self._push_facets(buckets)
            ids = []
            if include_system_ids:
                ids = self._fetch_rows_logged(
                    select(push_system.c.system_code).where(push_system.c.is_deleted == "N")
                    .order_by(push_system.c.system_code, push_system.c.system_id),
                    purpose="push complete system id options", method="get_push_system_page",
                )
            frequencies = self._fetch_rows_logged(
                select(push_job.c.freq_type, func.count().label("total"))
                .select_from(push_job.join(push_system, push_job.c.system_id == push_system.c.system_id))
                .where(push_job.c.is_deleted == "N", push_system.c.is_deleted == "N")
                .group_by(push_job.c.freq_type),
                purpose="push global frequency options and job count", method="get_push_system_page",
            )
            return {
                "items": items, "total": total, "page": page, "pageSize": page_size,
                "facets": facets,
                "options": {
                    "systemIds": [row["system_code"] for row in ids],
                    "protocols": sorted(facets["protocol"]), "depts": sorted(facets["dept"]),
                    "freqTypes": sorted({row["freq_type"] for row in frequencies if row.get("freq_type")}),
                },
                "stats": {"systemCount": system_count, "jobCount": sum(int(row["total"]) for row in frequencies)},
            }

    def get_push_systems(self, status=None, protocol=None, dept=None, keyword=None, page=None, page_size=None,
                         importance_level=None):
        with database_transaction():
            return self._load_public_systems(
                status=status,
                protocol=protocol,
                dept=dept,
                keyword=keyword,
                page=page,
                page_size=page_size,
                importance_level=importance_level,
            )

    def get_push_system_detail(self, system_id):
        with database_transaction():
            return self._get_public_system_detail(system_id)

    def get_push_system_admin_detail(self, system_id):
        with database_transaction():
            return self._get_db_system_detail(system_id)

    @actor_aware
    def create_push_system(self, payload):
        with operation_log_service.audit(
            module_name="下游推送",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=_payload_id(payload),
            operation_desc="新增下游系统",
        ) as audit:
            result, after_data = self._create_push_system(payload)
            audit.operation_object = after_data["id"]
            audit.after = after_data
            return result

    def _create_push_system(self, payload):
        system = self._normalize_system_payload(payload)
        self._ensure_db_system_absent(system["id"])
        system_id = self._get_next_id(push_system, push_system.c.system_id)
        master_system_id = self._get_next_id(system_table, system_table.c.system_id)
        after_data = deepcopy(system)

        statements = [
            insert(system_table).values(
                system_id=master_system_id,
                system_code=system["id"],
                system_name=system["name"],
                system_abbr=system["abbr"],
                description_text=system["desc"],
                system_type="downstream",
                department_name=system["dept"],
                status_code=system["status"],
                created_by=self._default_operator,
                updated_by=self._default_operator,
            ),
            insert(push_system).values(
                system_id=system_id,
                master_system_id=master_system_id,
                system_code=system["id"],
                system_name=system["name"],
                system_abbr=system["abbr"],
                protocol_type=system["protocol"],
                host_name=system["host"],
                port_no=int(system["port"]),
                account_name=system["account"],
                auth_type=system["auth"],
                contact_name=system["downstreamContact"],
                data_developer_contact_name=system["dataDeveloperContact"],
                dept_name=system["dept"],
                system_desc=system["desc"],
                status_code=system["status"],
                importance_level_code=system["importanceLevel"],
                latest_output_time=system["latestOutputTime"] or None,
                job_count=len(system["jobs"]),
                created_by=self._default_operator,
                updated_by=self._default_operator,
            ),
        ]
        self._execute_statements(statements)
        self._write_job_batch(*self._job_batch(system_id, system["jobs"]))
        self._db.execute(self._insert_change_log(
            system_id, None, "SYSTEM", system["id"], "CREATE_SYSTEM", "创建下游系统", None, after_data,
        ))
        return self._get_public_system_detail(system["id"]), after_data

    @actor_aware
    def update_push_system(self, system_id, payload, *, metadata_only=False):
        if metadata_only and isinstance(payload, dict) and "jobs" in payload:
            raise PushValidationError([{"field": "jobs", "message": "系统信息更新不接受作业明细"}])
        with operation_log_service.audit(
            module_name="下游推送",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=system_id,
            operation_desc="编辑下游系统",
        ) as audit:
            result, current, after_data = self._update_push_system(system_id, payload, metadata_only=metadata_only)
            audit.operation_object = after_data["id"]
            audit.before = current
            audit.after = after_data
            return result

    def _update_push_system(self, system_id, payload, *, metadata_only):
        current_row = self._get_db_system_detail_row(system_id, for_update=True)
        if metadata_only and current_row["system_code"] != system_id:
            raise PushSystemNotFoundError(system_id)
        current = self._to_system(current_row, []) if metadata_only else self._get_db_system_detail(system_id, row=current_row)
        system = self._normalize_system_payload(payload, existing_jobs=current.get("jobs", []), current_system=current)
        self._ensure_db_system_absent(system["id"], exclude_system_id=current_row["system_id"])
        system_pk = int(current_row["system_id"])
        master_system_id = int(current_row["master_system_id"])
        after_data = deepcopy(system)
        if metadata_only:
            # Neither an empty list nor the current page describes the jobs.
            # Omit them from both audit snapshots and leave job_count untouched.
            current.pop("jobs")
            after_data.pop("jobs")

        statements = [
            update(system_table)
            .where(system_table.c.system_id == master_system_id)
            .values(
                system_code=system["id"],
                system_name=system["name"],
                system_abbr=system["abbr"],
                description_text=system["desc"],
                department_name=system["dept"],
                status_code=system["status"],
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
            ),
            update(push_system)
            .where(push_system.c.system_id == system_pk)
            .values(
                system_code=system["id"],
                system_name=system["name"],
                system_abbr=system["abbr"],
                protocol_type=system["protocol"],
                host_name=system["host"],
                port_no=int(system["port"]),
                account_name=system["account"],
                auth_type=system["auth"],
                contact_name=system["downstreamContact"],
                data_developer_contact_name=system["dataDeveloperContact"],
                dept_name=system["dept"],
                system_desc=system["desc"],
                status_code=system["status"],
                importance_level_code=system["importanceLevel"],
                latest_output_time=system["latestOutputTime"] or None,
                updated_by=self._default_operator,
                updated_at=func.current_timestamp(),
                **({} if metadata_only else {"job_count": len(system["jobs"])}),
            ),
        ]
        if not metadata_only:
            jobs, fields = self._job_batch(system_pk, system["jobs"])
            statements.extend(self._delete_db_jobs_statements(system_pk))
        self._execute_statements(statements)
        if not metadata_only:
            self._write_job_batch(jobs, fields)
        self._db.execute(self._insert_change_log(
            system_pk, None, "SYSTEM", system["id"], "UPDATE_SYSTEM", "更新下游系统", current, after_data,
        ))
        if metadata_only:
            updated = self._get_db_system_detail_row(system["id"], public=True)
            result = self._to_public_system(updated, [])
            result.pop("jobs")
        else:
            result = self._get_public_system_detail(system["id"])
        return result, current, after_data

    @actor_aware
    def delete_push_system(self, system_id):
        with operation_log_service.audit(
            module_name="下游推送",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=system_id,
            operation_desc="删除下游系统",
        ) as audit:
            current = self._delete_push_system(system_id)
            audit.operation_object = current["id"]
            audit.before = current

    def _delete_push_system(self, system_id):
        current_row = self._get_db_system_detail_row(system_id, for_update=True)
        current = self._get_db_system_detail(system_id, row=current_row)
        system_pk = int(current_row["system_id"])
        statements = [
            self._insert_change_log(
                system_pk,
                None,
                "SYSTEM",
                current["id"],
                "DELETE_SYSTEM",
                "删除下游系统",
                current,
                None,
            ),
            *self._delete_db_jobs_statements(system_pk),
            delete(push_system).where(push_system.c.system_id == system_pk),
        ]
        self._execute_statements(statements)
        return current

    @actor_aware
    def create_push_job(self, system_id, payload):
        with operation_log_service.audit(
            module_name="下游推送",
            operation_type=OPERATION_TYPE_CREATE,
            operation_object=f"{system_id} / {_payload_id(payload)}",
            operation_desc="新增推送作业",
        ) as audit:
            result, after_data = self._create_push_job(system_id, payload)
            audit.operation_object = f"{system_id} / {after_data['id']}"
            audit.after = after_data
            return result

    def _create_push_job(self, system_id, payload):
        system_row = self._get_db_system_detail_row(system_id, public=True, for_update=True)
        job = self._normalize_job_payload(payload)
        system_pk = int(system_row["system_id"])
        self._ensure_db_job_absent(system_pk, job["id"], system_id)
        jobs, fields = self._job_batch(system_pk, [job])
        job_pk = jobs[0]["job_id"]
        after_data = deepcopy(job)
        self._write_job_batch(jobs, fields)
        statements = [
            self._refresh_system_job_count_statement(system_pk),
            self._insert_change_log(
                system_pk,
                job_pk,
                "JOB",
                job["id"],
                "CREATE_JOB",
                "创建推送作业",
                None,
                after_data,
            ),
        ]
        self._execute_statements(statements)
        row = self._get_db_job_row(system_pk, job["id"], system_id, admin=False)
        return self._job_detail(row, admin=False), after_data

    @actor_aware
    def update_push_job(self, system_id, job_id, payload):
        with operation_log_service.audit(
            module_name="下游推送",
            operation_type=OPERATION_TYPE_UPDATE,
            operation_object=f"{system_id} / {job_id}",
            operation_desc="编辑推送作业",
        ) as audit:
            result, current_job, after_data = self._update_push_job(system_id, job_id, payload)
            audit.operation_object = f"{system_id} / {after_data['id']}"
            audit.before = current_job
            audit.after = after_data
            return result

    def _update_push_job(self, system_id, job_id, payload):
        system_pk = int(self._get_db_system_detail_row(system_id, public=True, for_update=True)["system_id"])
        job_row = self._get_db_job_row(system_pk, job_id, system_id, admin=True)
        current_job = self._job_detail(job_row, admin=True)
        job = self._normalize_job_payload(payload, current_job=current_job)
        self._ensure_db_job_absent(system_pk, job["id"], system_id, exclude_job_id=job_row["job_id"])
        after_data = deepcopy(job)
        job_pk = int(job_row["job_id"])

        fields = self._field_rows([(job_pk, job)])
        self._execute_statements([
            update(push_job).where(push_job.c.job_id == job_pk).values(
                **self._job_values(job), updated_at=func.current_timestamp(),
            ),
            delete(push_job_field).where(push_job_field.c.job_id == job_pk),
        ])
        self._write_job_batch([], fields)
        statements = [
            self._insert_change_log(
                system_pk,
                job_pk,
                "JOB",
                job["id"],
                "UPDATE_JOB",
                "更新推送作业",
                current_job,
                after_data,
            ),
        ]
        self._execute_statements(statements)
        row = self._get_db_job_row(system_pk, job["id"], system_id, admin=False)
        return self._job_detail(row, admin=False), current_job, after_data

    @actor_aware
    def delete_push_job(self, system_id, job_id):
        with operation_log_service.audit(
            module_name="下游推送",
            operation_type=OPERATION_TYPE_DELETE,
            operation_object=f"{system_id} / {job_id}",
            operation_desc="删除推送作业",
        ) as audit:
            audit.before = self._delete_push_job(system_id, job_id)

    def _delete_push_job(self, system_id, job_id):
        system_pk = int(self._get_db_system_detail_row(system_id, public=True, for_update=True)["system_id"])
        job_row = self._get_db_job_row(system_pk, job_id, system_id, admin=True)
        current_job = self._job_detail(job_row, admin=True)
        job_pk = int(job_row["job_id"])

        statements = [
            self._insert_change_log(
                system_pk,
                job_pk,
                "JOB",
                job_id,
                "DELETE_JOB",
                "删除推送作业",
                current_job,
                None,
            ),
            delete(push_job_field).where(push_job_field.c.job_id == job_pk),
            delete(push_job).where(push_job.c.job_id == job_pk),
            self._refresh_system_job_count_statement(system_pk),
        ]
        self._execute_statements(statements)
        return current_job


push_service = PushService()
