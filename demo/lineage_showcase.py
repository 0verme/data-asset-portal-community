"""Public Demo entry points for the persisted retail lineage snapshot."""


def lineage_showcase(profile, snapshot_id):
    if profile != "public_demo":
        return None

    from .retail_lineage import SNAPSHOT_ID

    if snapshot_id != SNAPSHOT_ID:
        return None
    return {
        "asset_ids": (
            "DWS_TRADE_SALES_STAT_1D",
            "DWS_MARKETING_CONVERSION_STAT_1D",
            "DWS_MEMBER_ACTIVITY_STAT_1D",
            "DWM_FULFILLMENT_DELIVERY_1D",
            "DWS_STORE_TARGET_PROGRESS_1D",
        ),
        "depth": 3,
        "view": "detail",
    }
