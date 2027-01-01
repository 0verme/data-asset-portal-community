-- Current Community schema baseline. Fresh installations only.
CREATE TABLE IF NOT EXISTS dwp.p_system (
    system_id INTEGER PRIMARY KEY,
    system_code TEXT NOT NULL UNIQUE,
    system_name TEXT NOT NULL,
    system_abbr TEXT NOT NULL DEFAULT '',
    description_text TEXT,
    system_type TEXT NOT NULL DEFAULT 'business',
    department_name TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dwp.p_data_source (
    source_id INTEGER PRIMARY KEY,
    source_code TEXT NOT NULL UNIQUE,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    description_text TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dwp.p_api_asset (
    api_pk INTEGER PRIMARY KEY,
    api_code TEXT NOT NULL UNIQUE,
    api_name TEXT NOT NULL,
    method_code TEXT NOT NULL,
    path_text TEXT NOT NULL,
    version_text TEXT,
    system_id INTEGER,
    downstream_system_id INTEGER,
    api_type TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    owner_dept_name TEXT NOT NULL,
    owner_name TEXT NOT NULL,
    maintainer_name TEXT,
    description_text TEXT,
    remark_desc TEXT,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (system_id) REFERENCES p_system(system_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_api_asset_filter
    ON p_api_asset (status_code, method_code, system_id);

CREATE TABLE IF NOT EXISTS dwp.p_api_param (
    param_pk INTEGER PRIMARY KEY, api_code TEXT NOT NULL, param_name TEXT NOT NULL,
    param_in TEXT NOT NULL, data_type TEXT NOT NULL, required_flag TEXT NOT NULL DEFAULT 'N',
    description_text TEXT, example_value TEXT, sort_no INTEGER NOT NULL DEFAULT 0,
    UNIQUE(api_code,param_name,param_in)
);
CREATE TABLE IF NOT EXISTS dwp.p_api_response_field (
    field_pk INTEGER PRIMARY KEY, api_code TEXT NOT NULL, field_name TEXT NOT NULL,
    data_type TEXT NOT NULL, description_text TEXT, example_value TEXT,
    sort_no INTEGER NOT NULL DEFAULT 0, UNIQUE(api_code,field_name)
);
CREATE TABLE IF NOT EXISTS dwp.p_api_relation (
    relation_pk INTEGER PRIMARY KEY, api_code TEXT NOT NULL, relation_type TEXT NOT NULL,
    target_code TEXT NOT NULL, target_name TEXT, sort_no INTEGER NOT NULL DEFAULT 0,
    UNIQUE(api_code,relation_type,target_code)
);

CREATE TABLE IF NOT EXISTS dwp.p_field_mapping_table (
    table_pk INTEGER PRIMARY KEY,
    data_source_id INTEGER,
    upstream_system_id INTEGER NOT NULL,
    source_table_name TEXT NOT NULL,
    source_table_cn TEXT,
    target_layer_code TEXT NOT NULL DEFAULT 'DWF',
    target_table_name TEXT,
    load_mode TEXT,
    field_total_count INTEGER NOT NULL DEFAULT 0,
    mapped_field_count INTEGER NOT NULL DEFAULT 0,
    latest_mapping_time TIMESTAMP,
    table_desc TEXT,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (data_source_id) REFERENCES p_data_source(source_id) ON DELETE RESTRICT,
    FOREIGN KEY (upstream_system_id) REFERENCES p_upstream_system(system_pk) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_field_mapping_table_source
    ON p_field_mapping_table (data_source_id, source_table_name);
CREATE INDEX IF NOT EXISTS dwp.idx_p_field_mapping_table_identity
    ON p_field_mapping_table (
        upstream_system_id, source_table_name, target_layer_code, target_table_name, load_mode
    );

CREATE TABLE IF NOT EXISTS dwp.p_field_mapping_field (
    field_pk INTEGER PRIMARY KEY,
    table_pk INTEGER NOT NULL,
    source_field_name TEXT NOT NULL,
    source_field_type TEXT,
    source_field_comment TEXT,
    target_field_name TEXT,
    mapping_rule TEXT NOT NULL DEFAULT '待补充',
    field_order INTEGER NOT NULL DEFAULT 0,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (table_pk) REFERENCES p_field_mapping_table(table_pk) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_field_mapping_field_table_deleted
    ON p_field_mapping_field (table_pk, is_deleted);

CREATE TABLE IF NOT EXISTS dwp.p_role (
  role_code TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT,
  builtin TEXT NOT NULL DEFAULT 'N', enabled TEXT NOT NULL DEFAULT 'Y',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_permission (
  permission_code TEXT PRIMARY KEY, resource TEXT NOT NULL, action TEXT NOT NULL,
  name TEXT NOT NULL, description TEXT
);
CREATE TABLE IF NOT EXISTS dwp.p_role_permission (
  role_code TEXT NOT NULL, permission_code TEXT NOT NULL,
  PRIMARY KEY (role_code, permission_code),
  FOREIGN KEY (role_code) REFERENCES p_role(role_code) ON DELETE CASCADE,
  FOREIGN KEY (permission_code) REFERENCES p_permission(permission_code) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_role_permission_permission
  ON p_role_permission(permission_code);

CREATE TABLE IF NOT EXISTS dwp.p_admin_user (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  display_name TEXT, role TEXT NOT NULL DEFAULT 'admin', status TEXT NOT NULL DEFAULT 'ACTIVE',
  last_login_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  session_version INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_account_activity (
  user_id BIGINT NOT NULL, category VARCHAR(16) NOT NULL,
  resource VARCHAR(16) NOT NULL, resource_id VARCHAR(64) NOT NULL,
  sequence_no BIGINT NOT NULL,
  PRIMARY KEY (user_id, category, resource, resource_id)
);
CREATE TABLE IF NOT EXISTS dwp.p_ai_credential (
  kind VARCHAR(16) NOT NULL,
  ciphertext TEXT NOT NULL,
  PRIMARY KEY (kind)
);
CREATE TABLE IF NOT EXISTS dwp.p_search_hot_keyword (
  id INTEGER PRIMARY KEY, keyword TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'all', sort_order INTEGER NOT NULL DEFAULT 0,
  enabled TEXT NOT NULL DEFAULT 'Y',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT ck_p_search_hot_keyword_keyword_nonempty CHECK (keyword <> ''),
  CONSTRAINT uq_p_search_hot_keyword_category UNIQUE (keyword, category)
);
CREATE TABLE IF NOT EXISTS dwp.p_asset_domain (
  domain_code TEXT PRIMARY KEY, domain_name TEXT NOT NULL, display_order INTEGER NOT NULL DEFAULT 0,
  is_active TEXT NOT NULL DEFAULT 'Y', is_deleted TEXT NOT NULL DEFAULT 'N'
);
CREATE TABLE IF NOT EXISTS dwp.p_asset_layer (
  layer_code TEXT PRIMARY KEY, layer_name TEXT NOT NULL, display_order INTEGER NOT NULL DEFAULT 0,
  is_active TEXT NOT NULL DEFAULT 'Y', is_deleted TEXT NOT NULL DEFAULT 'N'
);
CREATE TABLE IF NOT EXISTS dwp.p_asset_table (
  asset_id INTEGER PRIMARY KEY, table_name TEXT NOT NULL, table_cn_name TEXT,
  schema_name TEXT NOT NULL DEFAULT 'dwp', catalog_name TEXT, database_name TEXT,
  source_key TEXT, asset_type TEXT, external_id TEXT, qualified_name TEXT,
  layer_code TEXT, domain_code TEXT, owner_name TEXT, grain_desc TEXT,
  cycle_desc TEXT, table_desc TEXT, field_count INTEGER NOT NULL DEFAULT 0,
  is_deleted TEXT NOT NULL DEFAULT 'N', created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (source_key, asset_type, external_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_asset_table_filter
    ON p_asset_table (layer_code, domain_code);
CREATE TABLE IF NOT EXISTS dwp.p_asset_field (
  field_id INTEGER PRIMARY KEY, asset_id INTEGER NOT NULL, field_name TEXT NOT NULL,
  field_cn_name TEXT, data_type TEXT, field_order INTEGER NOT NULL DEFAULT 0,
  nullable_flag TEXT NOT NULL DEFAULT 'Y', pk_flag TEXT NOT NULL DEFAULT 'N',
  partition_flag TEXT NOT NULL DEFAULT 'N', enum_desc TEXT, field_desc TEXT,
  is_deleted TEXT NOT NULL DEFAULT 'N', created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_asset_field_active
    ON p_asset_field (asset_id, is_deleted);
CREATE TABLE IF NOT EXISTS dwp.p_asset_change_log (
  change_id INTEGER PRIMARY KEY, asset_id INTEGER, table_name TEXT NOT NULL,
  change_type TEXT NOT NULL, change_summary TEXT, before_json TEXT, after_json TEXT,
  operator_name TEXT NOT NULL DEFAULT 'system',
  change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_root_category (
  category_id INTEGER PRIMARY KEY, category_name TEXT NOT NULL UNIQUE,
  display_order INTEGER NOT NULL DEFAULT 0, is_deleted TEXT NOT NULL DEFAULT 'N',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_root_item (
  root_id INTEGER PRIMARY KEY, root_abbr TEXT NOT NULL UNIQUE, root_en_name TEXT,
  root_cn_name TEXT NOT NULL, category_name TEXT NOT NULL, root_desc TEXT, root_example TEXT,
  is_deleted TEXT NOT NULL DEFAULT 'N', created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_indicator_item (
  indicator_pk INTEGER PRIMARY KEY, indicator_id TEXT NOT NULL UNIQUE,
  indicator_name TEXT NOT NULL, meaning_desc TEXT, result_table_name TEXT,
  result_field_name TEXT, source_asset_id INTEGER, result_field_id INTEGER,
  aggregation_code TEXT, semantic_state TEXT NOT NULL DEFAULT 'candidate',
  dimension_code TEXT NOT NULL, caliber_desc TEXT,
  caliber_formula TEXT, caliber_sql TEXT,
  path_desc TEXT, status_code TEXT NOT NULL, registrar_name TEXT NOT NULL,
  registered_date TEXT NOT NULL, is_deleted TEXT NOT NULL DEFAULT 'N',
  created_by TEXT NOT NULL DEFAULT 'system', created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system', updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_indicator_semantic_ref
  ON p_indicator_item (source_asset_id, result_field_id);
CREATE TABLE IF NOT EXISTS dwp.p_indicator_source (
  source_pk INTEGER PRIMARY KEY, indicator_pk INTEGER NOT NULL,
  source_asset_id INTEGER, source_field_id INTEGER,
  source_order INTEGER NOT NULL DEFAULT 0, is_deleted TEXT NOT NULL DEFAULT 'N',
  created_by TEXT NOT NULL DEFAULT 'system', created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system', updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_indicator_source_lookup
  ON p_indicator_source (indicator_pk, is_deleted, source_order);
CREATE INDEX IF NOT EXISTS dwp.idx_p_indicator_source_field
  ON p_indicator_source (source_asset_id, source_field_id);
CREATE TABLE IF NOT EXISTS dwp.p_indicator_path_config (
  id INTEGER PRIMARY KEY, parent_id INTEGER, path_code TEXT NOT NULL UNIQUE,
  path_name TEXT NOT NULL, dimension_code TEXT NOT NULL, path_level INTEGER NOT NULL,
  full_path TEXT NOT NULL UNIQUE, sort_order INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'enabled', remark TEXT,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_operation_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, user_name TEXT, dept_name TEXT,
  module_name TEXT NOT NULL, operation_type TEXT NOT NULL,
  operation_object TEXT, operation_desc TEXT, request_method TEXT,
  request_url TEXT, request_params TEXT, result_status TEXT NOT NULL DEFAULT 'success',
  error_message TEXT, ip_address TEXT, user_agent TEXT,
  cost_time_ms INTEGER NOT NULL DEFAULT 0, remark TEXT,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_operation_log_time
  ON p_operation_log (created_at, id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_operation_log_user_time
  ON p_operation_log (user_id, created_at, id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_operation_log_object
  ON p_operation_log (operation_object);
CREATE INDEX IF NOT EXISTS dwp.idx_p_operation_log_remark
  ON p_operation_log (remark);

CREATE TABLE IF NOT EXISTS dwp.p_menu (
  menu_id INTEGER PRIMARY KEY, menu_code TEXT NOT NULL UNIQUE, menu_name TEXT NOT NULL,
  menu_icon TEXT NOT NULL DEFAULT 'grid', menu_path TEXT,
  display_order INTEGER NOT NULL DEFAULT 0, nav_placement TEXT NOT NULL DEFAULT 'more',
  admin_only TEXT NOT NULL DEFAULT 'N', is_active TEXT NOT NULL DEFAULT 'Y',
  menu_desc TEXT, remark TEXT, created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_code_category (
  category_id INTEGER PRIMARY KEY, category_code TEXT NOT NULL UNIQUE,
  category_name TEXT NOT NULL, category_desc TEXT,
  display_order INTEGER NOT NULL DEFAULT 0, is_active TEXT NOT NULL DEFAULT 'Y',
  remark TEXT, created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_code_item (
  item_id INTEGER PRIMARY KEY, category_code TEXT NOT NULL,
  item_code TEXT NOT NULL, item_name TEXT NOT NULL, item_value TEXT,
  item_desc TEXT, display_order INTEGER NOT NULL DEFAULT 0, ext_json TEXT,
  is_active TEXT NOT NULL DEFAULT 'Y', remark TEXT,
  created_by TEXT NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by TEXT NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(category_code, item_code)
);
CREATE TABLE IF NOT EXISTS dwp.p_ai_llm_daily_usage (
  scope_key TEXT NOT NULL PRIMARY KEY,
  business_date TEXT NOT NULL,
  used_count INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT ck_p_ai_llm_daily_usage_nonnegative CHECK (used_count >= 0)
);
CREATE TABLE IF NOT EXISTS dwp.p_root_change_log (
  change_id INTEGER PRIMARY KEY, root_id INTEGER, root_abbr TEXT NOT NULL,
  change_type TEXT NOT NULL, change_summary TEXT, before_json TEXT, after_json TEXT,
  operator_name TEXT NOT NULL DEFAULT 'system',
  change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS dwp.p_indicator_change_log (
  change_id INTEGER PRIMARY KEY, indicator_pk INTEGER, indicator_id TEXT NOT NULL,
  change_type TEXT NOT NULL, change_summary TEXT, before_json TEXT, after_json TEXT,
  operator_name TEXT NOT NULL DEFAULT 'system',
  change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Open repository modules: upstream, push, report, manual code tables, lineage.
CREATE TABLE IF NOT EXISTS dwp.p_upstream_system (
    system_pk INTEGER PRIMARY KEY,
    data_source_id INTEGER,
    system_id TEXT NOT NULL UNIQUE,
    system_abbr TEXT NOT NULL,
    system_name TEXT NOT NULL,
    db_type TEXT NOT NULL,
    host_name TEXT NOT NULL,
    db_name TEXT,
    schema_name TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    owner_name TEXT,
    dept_name TEXT,
    system_desc TEXT,
    unload_count INTEGER NOT NULL DEFAULT 0,
    unload_interval_minutes INTEGER,
    unload_start_time TEXT,
    unload_end_time TEXT,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (data_source_id) REFERENCES p_data_source(source_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_upstream_system_data_source
    ON p_upstream_system (data_source_id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_upstream_system_ix_01
    ON p_upstream_system (status_code, db_type);

CREATE TABLE IF NOT EXISTS dwp.p_upstream_unload_time (
    time_pk INTEGER PRIMARY KEY,
    system_pk INTEGER NOT NULL,
    unload_time TEXT NOT NULL,
    display_order INTEGER NOT NULL DEFAULT 0,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(system_pk, unload_time),
    FOREIGN KEY (system_pk) REFERENCES p_upstream_system(system_pk) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_upstream_unload_time_ix_01
    ON p_upstream_unload_time (system_pk, display_order);

CREATE TABLE IF NOT EXISTS dwp.p_upstream_change_log (
    change_id INTEGER PRIMARY KEY,
    system_pk INTEGER,
    system_id TEXT NOT NULL,
    change_type TEXT NOT NULL,
    change_summary TEXT,
    before_json TEXT,
    after_json TEXT,
    operator_name TEXT NOT NULL DEFAULT 'system',
    change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_upstream_change_log_ix_01
    ON p_upstream_change_log (system_id, change_time);

CREATE TABLE IF NOT EXISTS dwp.p_push_system (
    system_id INTEGER PRIMARY KEY,
    master_system_id INTEGER,
    system_code TEXT NOT NULL UNIQUE,
    system_name TEXT NOT NULL,
    system_abbr TEXT NOT NULL,
    protocol_type TEXT NOT NULL,
    host_name TEXT NOT NULL,
    port_no INTEGER NOT NULL,
    account_name TEXT,
    auth_type TEXT,
    contact_name TEXT,
    data_developer_contact_name TEXT,
    dept_name TEXT,
    system_desc TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    importance_level_code TEXT NOT NULL DEFAULT 'normal',
    latest_output_time TEXT,
    job_count INTEGER NOT NULL DEFAULT 0,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (master_system_id) REFERENCES p_system(system_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_system_master
    ON p_push_system (master_system_id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_system_ix_01
    ON p_push_system (status_code, protocol_type, dept_name);

CREATE TABLE IF NOT EXISTS dwp.p_push_job (
    job_id INTEGER PRIMARY KEY,
    system_id INTEGER NOT NULL,
    job_code TEXT NOT NULL,
    job_name TEXT NOT NULL,
    source_path TEXT,
    source_file_name TEXT,
    target_path TEXT,
    target_file_name TEXT NOT NULL,
    freq_desc TEXT,
    freq_type TEXT,
    delimiter_code TEXT,
    encoding_type TEXT,
    row_count_desc TEXT,
    enabled_flag TEXT NOT NULL DEFAULT 'Y',
    job_desc TEXT,
    field_count INTEGER NOT NULL DEFAULT 0,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(system_id, job_code),
    FOREIGN KEY (system_id) REFERENCES p_push_system(system_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_job_ix_01
    ON p_push_job (system_id, enabled_flag, freq_type);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_job_ix_02
    ON p_push_job (system_id, is_deleted, job_code);

CREATE TABLE IF NOT EXISTS dwp.p_push_job_field (
    field_id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL,
    field_name TEXT NOT NULL,
    field_cn_name TEXT NOT NULL,
    field_order INTEGER NOT NULL DEFAULT 0,
    source_code TEXT,
    data_type TEXT NOT NULL,
    field_meaning TEXT,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(job_id, field_name),
    FOREIGN KEY (job_id) REFERENCES p_push_job(job_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_job_field_ix_01
    ON p_push_job_field (job_id, field_order);

CREATE TABLE IF NOT EXISTS dwp.p_push_change_log (
    change_id INTEGER PRIMARY KEY,
    system_id INTEGER,
    job_id INTEGER,
    object_type TEXT NOT NULL,
    object_code TEXT NOT NULL,
    change_type TEXT NOT NULL,
    change_summary TEXT,
    before_json TEXT,
    after_json TEXT,
    operator_name TEXT NOT NULL DEFAULT 'system',
    change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    trace_id TEXT
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_change_log_ix_01
    ON p_push_change_log (system_id, change_time);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_change_log_ix_02
    ON p_push_change_log (job_id, change_time);
CREATE INDEX IF NOT EXISTS dwp.idx_p_push_change_log_ix_03
    ON p_push_change_log (object_type, object_code, change_time);

CREATE TABLE IF NOT EXISTS dwp.p_report_asset (
    report_pk INTEGER PRIMARY KEY,
    report_code TEXT NOT NULL UNIQUE,
    report_name TEXT NOT NULL,
    report_alias TEXT,
    report_type TEXT NOT NULL,
    domain_name TEXT,
    freq_code TEXT,
    stat_period_code TEXT,
    date_caliber_code TEXT,
    date_caliber_other_desc TEXT,
    data_timeliness_code TEXT,
    data_timeliness_custom_desc TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    effective_date TEXT,
    expire_date TEXT,
    purpose_desc TEXT,
    stat_object_desc TEXT,
    stat_scope_desc TEXT,
    time_caliber_desc TEXT,
    filter_condition_desc TEXT,
    special_rule_desc TEXT,
    owner_dept_name TEXT NOT NULL,
    owner_name TEXT NOT NULL,
    maintainer_name TEXT,
    related_tables_json TEXT NOT NULL DEFAULT '[]',
    related_indicators_json TEXT NOT NULL DEFAULT '[]',
    remark_desc TEXT,
    is_deleted TEXT NOT NULL DEFAULT 'N',
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_report_asset_ix_01
    ON p_report_asset (status_code, report_type, domain_name);

CREATE TABLE IF NOT EXISTS dwp.p_manual_code_table (
    table_id INTEGER PRIMARY KEY,
    table_code TEXT NOT NULL UNIQUE,
    table_name TEXT NOT NULL,
    table_style TEXT NOT NULL,
    owner_name TEXT,
    status_code TEXT NOT NULL DEFAULT 'enabled',
    remark TEXT,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by TEXT NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (table_style IN ('enum', 'dim', 'status', 'map', 'custom')),
    CHECK (status_code IN ('enabled', 'disabled'))
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_manual_code_table_filter
    ON p_manual_code_table (table_style, status_code, updated_at);

CREATE TABLE IF NOT EXISTS dwp.p_manual_code_registration (
    table_id INTEGER NOT NULL,
    asset_id INTEGER,
    governance_kind VARCHAR(24) NOT NULL,
    purpose TEXT NOT NULL,
    maintenance_source_kind VARCHAR(24) NOT NULL,
    maintenance_ref TEXT,
    maintainer_principal VARCHAR(128) NOT NULL,
    row_version INTEGER NOT NULL,
    PRIMARY KEY (table_id),
    CONSTRAINT uq_manual_reg_asset UNIQUE (asset_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_manual_reg_kind ON p_manual_code_registration (governance_kind, table_id);

CREATE TABLE IF NOT EXISTS dwp.p_manual_code_table_standard (
    standard_version_id INTEGER NOT NULL,
    table_id INTEGER NOT NULL,
    authority VARCHAR(160) NOT NULL,
    standard_code VARCHAR(160) NOT NULL,
    scheme VARCHAR(48) NOT NULL,
    edition VARCHAR(96) NOT NULL,
    edition_key VARCHAR(64) NOT NULL,
    evidence_ref TEXT NOT NULL,
    effective_from DATE,
    status VARCHAR(16) NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (standard_version_id),
    CONSTRAINT uq_manual_standard_edition UNIQUE (table_id, edition_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_manual_std_status ON p_manual_code_table_standard (table_id, status, standard_version_id);

CREATE TABLE IF NOT EXISTS dwp.p_lineage_snapshot (
    snapshot_id TEXT PRIMARY KEY,
    generated_at TIMESTAMP NOT NULL,
    generator_name TEXT NOT NULL,
    generator_version TEXT NOT NULL,
    import_batch_id TEXT NOT NULL UNIQUE,
    source_key TEXT,
    content_hash TEXT,
    ingestion_id TEXT,
    status_code TEXT NOT NULL,
    generated_at_utc TIMESTAMP,
    CHECK (status_code IN ('ACTIVE', 'INACTIVE'))
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_lineage_status ON p_lineage_snapshot (status_code);
CREATE TABLE IF NOT EXISTS dwp.p_lineage_node (
    snapshot_id TEXT NOT NULL,
    node_id TEXT NOT NULL,
    kind_code TEXT NOT NULL,
    node_name TEXT NOT NULL,
    display_name TEXT NOT NULL,
    namespace_name TEXT NOT NULL,
    attributes_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, node_id),
    FOREIGN KEY (snapshot_id) REFERENCES p_lineage_snapshot(snapshot_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_lineage_node_lookup
    ON p_lineage_node (snapshot_id, kind_code, node_name);
CREATE TABLE IF NOT EXISTS dwp.p_lineage_edge (
    snapshot_id TEXT NOT NULL,
    edge_id TEXT NOT NULL,
    source_node_id TEXT NOT NULL,
    target_node_id TEXT NOT NULL,
    kind_code TEXT NOT NULL,
    evidence_type TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    evidence_description TEXT NOT NULL,
    confidence_code TEXT NOT NULL,
    generated_at TIMESTAMP NOT NULL,
    diagnostics_json TEXT NOT NULL,
    generated_at_utc TIMESTAMP,
    PRIMARY KEY (snapshot_id, edge_id),
    FOREIGN KEY (snapshot_id) REFERENCES p_lineage_snapshot(snapshot_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_lineage_edge_source
    ON p_lineage_edge (snapshot_id, source_node_id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_lineage_impact_source
    ON p_lineage_edge (snapshot_id, kind_code, source_node_id, edge_id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_lineage_edge_pair
    ON p_lineage_edge (snapshot_id, source_node_id, target_node_id);
CREATE INDEX IF NOT EXISTS dwp.idx_p_lineage_edge_target
    ON p_lineage_edge (snapshot_id, target_node_id);

CREATE TABLE IF NOT EXISTS dwp.p_recon_batch (
    batch_key VARCHAR(64) NOT NULL,
    generated_at VARCHAR(32) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    catalog_visible VARCHAR(1) NOT NULL,
    header_json TEXT NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_recon_generated ON p_recon_batch (generated_at, batch_key);
CREATE TABLE IF NOT EXISTS dwp.p_recon_target (
    batch_key VARCHAR(64) NOT NULL,
    target_table VARCHAR(250) NOT NULL,
    summary_status VARCHAR(16) NOT NULL,
    asset_id INTEGER,
    PRIMARY KEY (batch_key, target_table)
);
CREATE TABLE IF NOT EXISTS dwp.p_recon_row (
    batch_key VARCHAR(64) NOT NULL,
    relation_id VARCHAR(64) NOT NULL,
    source_table VARCHAR(250) NOT NULL,
    target_table VARCHAR(250) NOT NULL,
    target_schema VARCHAR(250) NOT NULL,
    category VARCHAR(16) NOT NULL,
    raw_status VARCHAR(16) NOT NULL,
    final_status VARCHAR(16) NOT NULL,
    is_public VARCHAR(1) NOT NULL,
    evidence_json TEXT NOT NULL,
    PRIMARY KEY (batch_key, relation_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_recon_target ON p_recon_row (batch_key, target_table, source_table);
CREATE INDEX IF NOT EXISTS dwp.idx_p_recon_status ON p_recon_row (batch_key, category, raw_status, is_public);

CREATE TABLE IF NOT EXISTS dwp.p_audit_batch (
    batch_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    generated_at VARCHAR(32) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    catalog_visible VARCHAR(1) NOT NULL,
    header_json TEXT NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_audit_scope ON p_audit_batch (scope_key, generated_at, batch_key);
CREATE INDEX IF NOT EXISTS dwp.idx_p_audit_latest ON p_audit_batch (generated_at, batch_key);
CREATE TABLE IF NOT EXISTS dwp.p_audit_fact (
    batch_key VARCHAR(64) NOT NULL,
    stable_key VARCHAR(64) NOT NULL,
    issue_type VARCHAR(40) NOT NULL,
    program VARCHAR(512) NOT NULL,
    program_search VARCHAR(512) NOT NULL,
    severity VARCHAR(128) NOT NULL,
    confidence VARCHAR(8) NOT NULL,
    disposition VARCHAR(16) NOT NULL,
    target_schema VARCHAR(250),
    target_table VARCHAR(250),
    is_public VARCHAR(1) NOT NULL,
    detail_json TEXT NOT NULL,
    PRIMARY KEY (batch_key, stable_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_audit_release ON p_audit_fact (batch_key, is_public, issue_type);
CREATE INDEX IF NOT EXISTS dwp.idx_p_audit_target ON p_audit_fact (batch_key, target_table);
CREATE INDEX IF NOT EXISTS dwp.idx_p_audit_program ON p_audit_fact (batch_key, program);

CREATE TABLE IF NOT EXISTS dwp.p_lineage_coverage (
    batch_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    generated_at VARCHAR(32) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    catalog_visible VARCHAR(1) NOT NULL,
    package_json TEXT NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_p_cov_current ON p_lineage_coverage (generated_at, batch_key);
CREATE INDEX IF NOT EXISTS dwp.idx_p_cov_scope ON p_lineage_coverage (scope_key, generated_at, batch_key);

CREATE TABLE IF NOT EXISTS dwp.p_ref_candidate_scope (
    slot VARCHAR(1) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    config_json TEXT NOT NULL,
    PRIMARY KEY (slot)
);

CREATE TABLE IF NOT EXISTS dwp.p_ref_candidate_release (
    batch_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_ref_release_scope ON p_ref_candidate_release (scope_key, batch_key);

CREATE TABLE IF NOT EXISTS dwp.p_ref_candidate_binding (
    batch_key VARCHAR(64) NOT NULL,
    table_key VARCHAR(250) NOT NULL,
    asset_id INTEGER NOT NULL,
    PRIMARY KEY (batch_key, table_key)
);

CREATE TABLE IF NOT EXISTS dwp.p_ref_directory (
    scope_key VARCHAR(64) NOT NULL,
    format_version INTEGER NOT NULL,
    release_count INTEGER NOT NULL,
    source_count INTEGER NOT NULL,
    pair_count INTEGER NOT NULL,
    latest_error_json TEXT,
    PRIMARY KEY (scope_key)
);

CREATE TABLE IF NOT EXISTS dwp.p_ref_source (
    candidate_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    position_no INTEGER NOT NULL,
    source_schema VARCHAR(250) NOT NULL,
    source_name VARCHAR(250) NOT NULL,
    has_unbound VARCHAR(1) NOT NULL,
    relation_count INTEGER NOT NULL,
    PRIMARY KEY (candidate_key)
);
CREATE INDEX IF NOT EXISTS dwp.idx_ref_source_page
    ON p_ref_source (scope_key, position_no);

CREATE TABLE IF NOT EXISTS dwp.p_ref_pair (
    candidate_key VARCHAR(64) NOT NULL,
    position_no INTEGER NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    batch_key VARCHAR(64) NOT NULL,
    relation_id VARCHAR(64) NOT NULL,
    target_schema VARCHAR(250) NOT NULL,
    target_name VARCHAR(250) NOT NULL,
    has_conflict VARCHAR(1) NOT NULL,
    source_binding INTEGER,
    target_binding INTEGER,
    snapshot_id VARCHAR(128) NOT NULL,
    source_node_id VARCHAR(256) NOT NULL,
    target_node_id VARCHAR(256) NOT NULL,
    sql_batch VARCHAR(128) NOT NULL,
    schedule_batch VARCHAR(128) NOT NULL,
    sql_observed VARCHAR(32) NOT NULL,
    schedule_observed VARCHAR(32) NOT NULL,
    program_count INTEGER NOT NULL,
    fact_count INTEGER NOT NULL,
    PRIMARY KEY (candidate_key, position_no)
);

CREATE TABLE IF NOT EXISTS dwp.p_ref_candidate_decision (
    candidate_key VARCHAR(64) NOT NULL,
    version INTEGER NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    source_table VARCHAR(250) NOT NULL,
    asset_id INTEGER NOT NULL,
    classification VARCHAR(24),
    reason VARCHAR(512) NOT NULL,
    evidence_revision VARCHAR(64) NOT NULL,
    evidence_version INTEGER NOT NULL,
    actor_id VARCHAR(64) NOT NULL,
    decided_at VARCHAR(32) NOT NULL,
    request_key VARCHAR(64) NOT NULL,
    request_hash VARCHAR(64) NOT NULL,
    PRIMARY KEY (candidate_key, version)
);
CREATE INDEX IF NOT EXISTS dwp.idx_ref_decision_request ON p_ref_candidate_decision (candidate_key, request_key);
CREATE INDEX IF NOT EXISTS dwp.idx_ref_decision_scope ON p_ref_candidate_decision (scope_key, candidate_key, version);

CREATE TABLE IF NOT EXISTS dwp.p_ref_candidate_evidence (
    candidate_key VARCHAR(64) NOT NULL,
    version INTEGER NOT NULL,
    relation_id VARCHAR(64) NOT NULL,
    fact_id VARCHAR(256) NOT NULL,
    batch_key VARCHAR(64) NOT NULL,
    snapshot_id VARCHAR(128) NOT NULL,
    program_id VARCHAR(256) NOT NULL,
    target_table VARCHAR(250) NOT NULL,
    target_asset_id INTEGER NOT NULL,
    source_physical_hash VARCHAR(64) NOT NULL,
    target_physical_hash VARCHAR(64) NOT NULL,
    PRIMARY KEY (candidate_key, version, relation_id, fact_id)
);

CREATE TABLE IF NOT EXISTS dwp.p_mapping_reference (
    reference_id VARCHAR(36) NOT NULL,
    field_pk INTEGER NOT NULL,
    table_id INTEGER NOT NULL,
    asset_id INTEGER NOT NULL,
    field_id INTEGER,
    standard_version_id INTEGER,
    source_role VARCHAR(24) NOT NULL,
    join_condition TEXT NOT NULL,
    processing_note TEXT NOT NULL,
    mapping_snapshot TEXT NOT NULL,
    status VARCHAR(16) NOT NULL,
    PRIMARY KEY (reference_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_mapping_ref_field ON p_mapping_reference (field_pk, reference_id);
CREATE INDEX IF NOT EXISTS dwp.idx_mapping_ref_reg ON p_mapping_reference (table_id, field_id, standard_version_id);

CREATE TABLE IF NOT EXISTS dwp.p_governance_todo (
    todo_id VARCHAR(36) NOT NULL,
    title VARCHAR(200) NOT NULL,
    description TEXT NOT NULL,
    priority VARCHAR(16) NOT NULL,
    assignee VARCHAR(64),
    due_date VARCHAR(10),
    note TEXT NOT NULL,
    resolution TEXT NOT NULL,
    source VARCHAR(16) NOT NULL,
    status VARCHAR(16) NOT NULL,
    is_deleted VARCHAR(1) NOT NULL,
    row_version INTEGER NOT NULL,
    created_by VARCHAR(64) NOT NULL,
    updated_by VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    PRIMARY KEY (todo_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_todo_updated ON p_governance_todo (is_deleted, updated_at, todo_id);
CREATE INDEX IF NOT EXISTS dwp.idx_todo_mine ON p_governance_todo (assignee, is_deleted, updated_at, todo_id);
CREATE INDEX IF NOT EXISTS dwp.idx_todo_status ON p_governance_todo (is_deleted, status, updated_at, todo_id);
CREATE INDEX IF NOT EXISTS dwp.idx_todo_due ON p_governance_todo (is_deleted, due_date, todo_id);

CREATE TABLE IF NOT EXISTS dwp.p_governance_todo_asset (
    todo_id VARCHAR(36) NOT NULL,
    asset_type VARCHAR(16) NOT NULL,
    asset_pk INTEGER NOT NULL,
    active VARCHAR(1) NOT NULL,
    PRIMARY KEY (todo_id, asset_type, asset_pk),
    FOREIGN KEY (todo_id) REFERENCES p_governance_todo(todo_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_todo_asset ON p_governance_todo_asset (asset_type, asset_pk, todo_id);

CREATE TABLE IF NOT EXISTS dwp.p_governance_todo_event (
    todo_id VARCHAR(36) NOT NULL,
    row_version INTEGER NOT NULL,
    action VARCHAR(16) NOT NULL,
    actor VARCHAR(64) NOT NULL,
    reason TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (todo_id, row_version),
    FOREIGN KEY (todo_id) REFERENCES p_governance_todo(todo_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS dwp.p_health_binding (
    binding_id VARCHAR(36) NOT NULL,
    catalog_id VARCHAR(64) NOT NULL,
    module VARCHAR(16) NOT NULL,
    asset_pk INTEGER NOT NULL,
    asset_key VARCHAR(256) NOT NULL,
    parent_pk INTEGER,
    parent_key VARCHAR(256),
    active VARCHAR(1) NOT NULL,
    PRIMARY KEY (binding_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_health_asset ON p_health_binding (module, asset_pk, active);
CREATE INDEX IF NOT EXISTS dwp.idx_health_parent ON p_health_binding (module, parent_pk, active);
CREATE INDEX IF NOT EXISTS dwp.idx_health_catalog_asset ON p_health_binding (catalog_id, module, asset_pk, active);

CREATE TABLE IF NOT EXISTS dwp.p_health_report (
    report_id VARCHAR(36) NOT NULL,
    catalog_id VARCHAR(64) NOT NULL,
    subject VARCHAR(64) NOT NULL,
    source VARCHAR(16) NOT NULL,
    policy_revision INTEGER NOT NULL,
    title VARCHAR(160) NOT NULL,
    summary TEXT NOT NULL,
    coverage_json TEXT NOT NULL,
    checked_at DATETIME NOT NULL,
    PRIMARY KEY (report_id)
);
CREATE INDEX IF NOT EXISTS dwp.idx_health_checked ON p_health_report (checked_at, report_id);
CREATE INDEX IF NOT EXISTS dwp.idx_health_subject ON p_health_report (catalog_id, subject, checked_at, report_id);

CREATE TABLE IF NOT EXISTS dwp.p_health_finding (
    report_id VARCHAR(36) NOT NULL,
    position INTEGER NOT NULL,
    binding_id VARCHAR(36) NOT NULL,
    rule_code VARCHAR(64),
    finding_key VARCHAR(64),
    evidence_json TEXT NOT NULL,
    recommendation TEXT NOT NULL,
    checked_at DATETIME NOT NULL,
    PRIMARY KEY (report_id, position),
    FOREIGN KEY (report_id) REFERENCES p_health_report(report_id) ON DELETE RESTRICT,
    FOREIGN KEY (binding_id) REFERENCES p_health_binding(binding_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_health_binding ON p_health_finding (binding_id, report_id);
CREATE INDEX IF NOT EXISTS dwp.idx_health_finding ON p_health_finding (finding_key, checked_at, report_id);

CREATE TABLE IF NOT EXISTS dwp.p_health_tracking (
    finding_key VARCHAR(64) NOT NULL,
    todo_id VARCHAR(36) NOT NULL,
    binding_id VARCHAR(36) NOT NULL,
    latest_report_id VARCHAR(36) NOT NULL,
    last_seen_at DATETIME NOT NULL,
    PRIMARY KEY (finding_key),
    CONSTRAINT uq_health_todo UNIQUE (todo_id),
    FOREIGN KEY (todo_id) REFERENCES p_governance_todo(todo_id) ON DELETE RESTRICT,
    FOREIGN KEY (binding_id) REFERENCES p_health_binding(binding_id) ON DELETE RESTRICT,
    FOREIGN KEY (latest_report_id) REFERENCES p_health_report(report_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS dwp.idx_health_tracking ON p_health_tracking (binding_id);

CREATE TABLE IF NOT EXISTS dwp.p_health_receipt (
    receipt_key VARCHAR(64) NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    report_id VARCHAR(36) NOT NULL,
    result_json TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (receipt_key),
    FOREIGN KEY (report_id) REFERENCES p_health_report(report_id) ON DELETE RESTRICT
);
