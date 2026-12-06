"""Parameter categories backed by a checked-in DAP runtime consumer."""

from .ai_llm_quota import AI_LLM_QUOTA_CATEGORY_CODE
from .recommendation_groups import RECOMMENDATION_GROUP_CATEGORY

RESERVED_PARAM_CATEGORY_CODES = frozenset({
    "RAG_SEARCH_CONFIG",
    AI_LLM_QUOTA_CATEGORY_CODE,
    "SITE_BRANDING_CONFIG",
    RECOMMENDATION_GROUP_CATEGORY,
})

# The tuple holds the default display name and the actual use of the category.
PORTAL_PARAM_CATEGORIES = {
    "UPSTREAM_DB_TYPE": ("上游数据库类型", "上游卸数 · 数据库类型编辑、筛选及校验"),
    "UPSTREAM_DEPT": ("归属部门", "上游卸数、下游推送、报表管理 · 归属部门选项"),
    "PUSH_PROTOCOL": ("推送协议", "下游推送 · 推送系统协议选项及校验"),
    "PUSH_AUTH_TYPE": ("推送认证方式", "下游推送 · 推送系统认证方式选项及校验"),
    "PUSH_DELIMITER": ("字段分隔符", "下游推送 · 作业分隔符选项及校验"),
    "FILE_ENCODING": ("文件编码", "下游推送 · 作业文件编码选项及校验"),
    "FREQ_TYPE": ("推送频率", "下游推送 · 作业频率选项及校验"),
    "SYSTEM_STATUS": ("系统状态", "上游卸数、下游推送、报表管理、指标管理 · 写入状态校验"),
    "REPORT_TYPE": ("报表类型", "报表管理 · 报表类型选项"),
    "REPORT_STAT_PERIOD": ("统计周期", "报表管理 · 统计周期选项"),
    "REPORT_DATE_CALIBER": ("统计口径", "报表管理 · 统计口径选项"),
    "REPORT_DATA_TIMELINESS": ("数据延迟", "报表管理 · 数据延迟选项"),
    "INDICATOR_DIMENSION": ("指标维度标签", "指标管理 · 覆盖维度标签"),
}

# These fixture/historical keys never establish ownership from a same-code
# table header alone, even on a deployment missing the legacy category record.
LEGACY_PARAM_CATEGORY_CODES = frozenset({
    "ORDER_STATUS", "CHANNEL_CODE", "MEMBER_LEVEL", "PRODUCT_STATUS",
    "RETURN_REASON", "PAYMENT_METHOD", "DATA_LAYER", "INDICATOR_STATUS",
    "SYSTEM_TYPE", "USER_STATUS",
})

MANUAL_VALUE_PROTECTED_CODES = (
    PORTAL_PARAM_CATEGORIES.keys() | RESERVED_PARAM_CATEGORY_CODES | LEGACY_PARAM_CATEGORY_CODES
)
