-- Current Community schema baseline for MySQL 8.0.
CREATE TABLE IF NOT EXISTS p_system (
    system_id BIGINT PRIMARY KEY, system_code VARCHAR(64) NOT NULL UNIQUE,
    system_name VARCHAR(256) NOT NULL, system_abbr VARCHAR(32) NOT NULL DEFAULT '',
    description_text VARCHAR(2000), system_type VARCHAR(64) NOT NULL DEFAULT 'business',
    department_name VARCHAR(128), status_code VARCHAR(32) NOT NULL DEFAULT 'enabled',
    is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_data_source (
    source_id BIGINT PRIMARY KEY, source_code VARCHAR(64) NOT NULL UNIQUE,
    source_name VARCHAR(256) NOT NULL, source_type VARCHAR(64) NOT NULL,
    description_text VARCHAR(2000), status_code VARCHAR(32) NOT NULL DEFAULT 'enabled',
    is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS p_api_asset (
  api_pk BIGINT PRIMARY KEY, api_code VARCHAR(64) NOT NULL UNIQUE,
  api_name VARCHAR(256) NOT NULL, method_code VARCHAR(10) NOT NULL,
  path_text VARCHAR(512) NOT NULL, version_text VARCHAR(64), system_id BIGINT,
  downstream_system_id BIGINT, api_type VARCHAR(64),
  status_code VARCHAR(32) NOT NULL DEFAULT 'enabled',
  owner_dept_name VARCHAR(128) NOT NULL, owner_name VARCHAR(64) NOT NULL,
  maintainer_name VARCHAR(64), description_text VARCHAR(2000), remark_desc VARCHAR(2000),
  is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_api_param (
  param_pk BIGINT PRIMARY KEY, api_code VARCHAR(64) NOT NULL, param_name VARCHAR(128) NOT NULL,
  param_in VARCHAR(16) NOT NULL, data_type VARCHAR(64) NOT NULL,
  required_flag CHAR(1) NOT NULL DEFAULT 'N', description_text VARCHAR(1000),
  example_value VARCHAR(1000), sort_no INTEGER NOT NULL DEFAULT 0,
  UNIQUE(api_code,param_name,param_in)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_api_response_field (
  field_pk BIGINT PRIMARY KEY, api_code VARCHAR(64) NOT NULL, field_name VARCHAR(128) NOT NULL,
  data_type VARCHAR(64) NOT NULL, description_text VARCHAR(1000), example_value VARCHAR(1000),
  sort_no INTEGER NOT NULL DEFAULT 0, UNIQUE(api_code,field_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_api_relation (
  relation_pk BIGINT PRIMARY KEY, api_code VARCHAR(64) NOT NULL,
  relation_type VARCHAR(16) NOT NULL, target_code VARCHAR(128) NOT NULL,
  target_name VARCHAR(256), sort_no INTEGER NOT NULL DEFAULT 0,
  UNIQUE(api_code,relation_type,target_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
ALTER TABLE p_api_asset ADD CONSTRAINT fk_p_api_asset_system
  FOREIGN KEY (system_id) REFERENCES p_system(system_id) ON DELETE RESTRICT;
CREATE INDEX idx_p_api_asset_filter ON p_api_asset(status_code, method_code, system_id);

CREATE TABLE IF NOT EXISTS p_field_mapping_table (
  table_pk BIGINT PRIMARY KEY, data_source_id BIGINT,
  upstream_system_id BIGINT NOT NULL, source_table_name VARCHAR(128) NOT NULL,
  source_table_cn VARCHAR(256), target_layer_code VARCHAR(32) NOT NULL DEFAULT 'DWF',
  target_table_name VARCHAR(128), load_mode VARCHAR(32),
  field_total_count INTEGER NOT NULL DEFAULT 0, mapped_field_count INTEGER NOT NULL DEFAULT 0,
  latest_mapping_time TIMESTAMP, table_desc VARCHAR(2000),
  is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_field_mapping_field (
  field_pk BIGINT PRIMARY KEY, table_pk BIGINT NOT NULL,
  source_field_name VARCHAR(128) NOT NULL, source_field_type VARCHAR(128),
  source_field_comment VARCHAR(1000), target_field_name VARCHAR(128),
  mapping_rule VARCHAR(64) NOT NULL DEFAULT '待补充', field_order INTEGER NOT NULL DEFAULT 0,
  is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
ALTER TABLE p_field_mapping_table ADD CONSTRAINT fk_p_field_mapping_data_source
  FOREIGN KEY (data_source_id) REFERENCES p_data_source(source_id) ON DELETE RESTRICT;
ALTER TABLE p_field_mapping_field ADD CONSTRAINT fk_p_field_mapping_field_table
  FOREIGN KEY (table_pk) REFERENCES p_field_mapping_table(table_pk) ON DELETE CASCADE;
CREATE INDEX idx_p_field_mapping_table_source
  ON p_field_mapping_table(data_source_id, source_table_name);
CREATE INDEX idx_p_field_mapping_table_identity
  ON p_field_mapping_table(
    upstream_system_id, source_table_name, target_layer_code, target_table_name, load_mode
  );
CREATE INDEX idx_p_field_mapping_field_table_deleted
  ON p_field_mapping_field(table_pk, is_deleted);

CREATE TABLE IF NOT EXISTS p_role (
  role_code VARCHAR(64) PRIMARY KEY, name VARCHAR(128) NOT NULL,
  description VARCHAR(2000), builtin CHAR(1) NOT NULL DEFAULT 'N',
  enabled CHAR(1) NOT NULL DEFAULT 'Y',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_permission (
  permission_code VARCHAR(128) PRIMARY KEY, resource VARCHAR(64) NOT NULL,
  action VARCHAR(32) NOT NULL, name VARCHAR(128) NOT NULL,
  description VARCHAR(2000)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_role_permission (
  role_code VARCHAR(64) NOT NULL, permission_code VARCHAR(128) NOT NULL,
  PRIMARY KEY (role_code, permission_code),
  CONSTRAINT fk_p_role_permission_role FOREIGN KEY (role_code)
    REFERENCES p_role(role_code) ON DELETE CASCADE,
  CONSTRAINT fk_p_role_permission_permission FOREIGN KEY (permission_code)
    REFERENCES p_permission(permission_code) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_role_permission_permission
  ON p_role_permission(permission_code);

CREATE TABLE IF NOT EXISTS p_admin_user (
  id BIGINT PRIMARY KEY, username VARCHAR(64) NOT NULL UNIQUE,
  password_hash VARCHAR(512) NOT NULL, display_name VARCHAR(128),
  role VARCHAR(16) NOT NULL DEFAULT 'admin', status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
  last_login_at TIMESTAMP, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  session_version INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_account_activity (
  user_id BIGINT NOT NULL, category VARCHAR(16) NOT NULL,
  resource VARCHAR(16) NOT NULL, resource_id VARCHAR(64) NOT NULL,
  sequence_no BIGINT NOT NULL,
  PRIMARY KEY (user_id, category, resource, resource_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_ai_credential (
  kind VARCHAR(16) NOT NULL,
  ciphertext TEXT NOT NULL,
  PRIMARY KEY (kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_search_hot_keyword (
  id INTEGER PRIMARY KEY, keyword VARCHAR(255) NOT NULL,
  category VARCHAR(32) NOT NULL DEFAULT 'all', sort_order INTEGER NOT NULL DEFAULT 0,
  enabled CHAR(1) NOT NULL DEFAULT 'Y',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT ck_p_search_hot_keyword_keyword_nonempty CHECK (keyword <> ''),
  CONSTRAINT uq_p_search_hot_keyword_category UNIQUE (keyword, category)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_asset_domain (
  domain_code VARCHAR(64) PRIMARY KEY, domain_name VARCHAR(256) NOT NULL,
  display_order INTEGER NOT NULL DEFAULT 0, is_active CHAR(1) NOT NULL DEFAULT 'Y',
  is_deleted CHAR(1) NOT NULL DEFAULT 'N'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_asset_layer (
  layer_code VARCHAR(32) PRIMARY KEY, layer_name VARCHAR(128) NOT NULL,
  display_order INTEGER NOT NULL DEFAULT 0, is_active CHAR(1) NOT NULL DEFAULT 'Y',
  is_deleted CHAR(1) NOT NULL DEFAULT 'N'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_asset_table (
  asset_id BIGINT PRIMARY KEY, table_name VARCHAR(256) NOT NULL,
  table_cn_name VARCHAR(256), schema_name VARCHAR(128) NOT NULL DEFAULT 'dwp',
  catalog_name VARCHAR(128), database_name VARCHAR(128),
  source_key VARCHAR(64), asset_type VARCHAR(64), external_id VARCHAR(256),
  qualified_name VARCHAR(512), layer_code VARCHAR(32), domain_code VARCHAR(64),
  owner_name VARCHAR(128), grain_desc VARCHAR(1000), cycle_desc VARCHAR(1000),
  table_desc VARCHAR(2000), field_count INTEGER NOT NULL DEFAULT 0,
  is_deleted CHAR(1) NOT NULL DEFAULT 'N',
  created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (source_key, asset_type, external_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_asset_table_filter
    ON p_asset_table (layer_code, domain_code);
CREATE TABLE IF NOT EXISTS p_asset_field (
  field_id BIGINT PRIMARY KEY, asset_id BIGINT NOT NULL, field_name VARCHAR(256) NOT NULL,
  field_cn_name VARCHAR(256), data_type VARCHAR(128), field_order INTEGER NOT NULL DEFAULT 0,
  nullable_flag CHAR(1) NOT NULL DEFAULT 'Y', pk_flag CHAR(1) NOT NULL DEFAULT 'N',
  partition_flag CHAR(1) NOT NULL DEFAULT 'N', enum_desc VARCHAR(2000),
  field_desc VARCHAR(2000), is_deleted CHAR(1) NOT NULL DEFAULT 'N',
  created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_asset_field_active
    ON p_asset_field (asset_id, is_deleted);
CREATE TABLE IF NOT EXISTS p_asset_change_log (
  change_id BIGINT PRIMARY KEY, asset_id BIGINT, table_name VARCHAR(256) NOT NULL,
  change_type VARCHAR(64) NOT NULL, change_summary VARCHAR(1000),
  before_json TEXT, after_json TEXT, operator_name VARCHAR(64) NOT NULL DEFAULT 'system',
  change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_root_category (
  category_id BIGINT PRIMARY KEY, category_name VARCHAR(64) NOT NULL UNIQUE,
  display_order INTEGER NOT NULL DEFAULT 0, is_deleted CHAR(1) NOT NULL DEFAULT 'N',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_root_item (
  root_id BIGINT PRIMARY KEY, root_abbr VARCHAR(64) NOT NULL UNIQUE,
  root_en_name VARCHAR(256), root_cn_name VARCHAR(256) NOT NULL,
  category_name VARCHAR(64) NOT NULL, root_desc VARCHAR(2000), root_example VARCHAR(2000),
  is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_indicator_item (
  indicator_pk BIGINT PRIMARY KEY, indicator_id VARCHAR(64) NOT NULL UNIQUE,
  indicator_name VARCHAR(256) NOT NULL, meaning_desc VARCHAR(4000),
  result_table_name VARCHAR(256), result_field_name VARCHAR(256),
  source_asset_id BIGINT, result_field_id BIGINT,
  aggregation_code VARCHAR(32), semantic_state VARCHAR(32) NOT NULL DEFAULT 'candidate',
  dimension_code VARCHAR(16) NOT NULL, caliber_desc VARCHAR(1000),
  caliber_formula TEXT, caliber_sql LONGTEXT,
  path_desc VARCHAR(1000), status_code VARCHAR(32) NOT NULL,
  registrar_name VARCHAR(64) NOT NULL, registered_date VARCHAR(10) NOT NULL,
  is_deleted CHAR(1) NOT NULL DEFAULT 'N', created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_indicator_semantic_ref
  ON p_indicator_item (source_asset_id, result_field_id);
CREATE TABLE IF NOT EXISTS p_indicator_source (
  source_pk BIGINT PRIMARY KEY, indicator_pk BIGINT NOT NULL,
  source_asset_id BIGINT, source_field_id BIGINT,
  source_order INTEGER NOT NULL DEFAULT 0, is_deleted CHAR(1) NOT NULL DEFAULT 'N',
  created_by VARCHAR(64) NOT NULL DEFAULT 'system', created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system', updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_indicator_source_lookup
  ON p_indicator_source (indicator_pk, is_deleted, source_order);
CREATE INDEX idx_p_indicator_source_field
  ON p_indicator_source (source_asset_id, source_field_id);
CREATE TABLE IF NOT EXISTS p_indicator_path_config (
  id BIGINT PRIMARY KEY, parent_id BIGINT, path_code VARCHAR(64) NOT NULL UNIQUE,
  path_name VARCHAR(256) NOT NULL, dimension_code VARCHAR(16) NOT NULL,
  path_level SMALLINT NOT NULL, full_path VARCHAR(512) NOT NULL UNIQUE,
  sort_order INTEGER NOT NULL DEFAULT 0, status VARCHAR(32) NOT NULL DEFAULT 'enabled',
  remark VARCHAR(1000), created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_operation_log (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id VARCHAR(64), user_name VARCHAR(128), dept_name VARCHAR(128),
  module_name VARCHAR(64) NOT NULL, operation_type VARCHAR(32) NOT NULL,
  operation_object VARCHAR(512), operation_desc VARCHAR(1024),
  request_method VARCHAR(16), request_url VARCHAR(512), request_params LONGTEXT,
  result_status VARCHAR(16) NOT NULL DEFAULT 'success', error_message TEXT,
  ip_address VARCHAR(64), user_agent VARCHAR(512), cost_time_ms INTEGER NOT NULL DEFAULT 0,
  remark VARCHAR(512), created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_operation_log_time
  ON p_operation_log (created_at, id);
CREATE INDEX idx_p_operation_log_user_time
  ON p_operation_log (user_id, created_at, id);
CREATE INDEX idx_p_operation_log_object
  ON p_operation_log (operation_object);
CREATE INDEX idx_p_operation_log_remark
  ON p_operation_log (remark);

CREATE TABLE IF NOT EXISTS p_menu (
  menu_id BIGINT PRIMARY KEY, menu_code VARCHAR(64) NOT NULL UNIQUE,
  menu_name VARCHAR(128) NOT NULL, menu_icon VARCHAR(64) NOT NULL DEFAULT 'grid',
  menu_path VARCHAR(256), display_order INTEGER NOT NULL DEFAULT 0,
  nav_placement VARCHAR(16) NOT NULL DEFAULT 'more',
  admin_only CHAR(1) NOT NULL DEFAULT 'N', is_active CHAR(1) NOT NULL DEFAULT 'Y',
  menu_desc VARCHAR(512), remark VARCHAR(1000),
  created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_code_category (
  category_id BIGINT PRIMARY KEY, category_code VARCHAR(64) NOT NULL UNIQUE,
  category_name VARCHAR(128) NOT NULL, category_desc VARCHAR(512),
  display_order INTEGER NOT NULL DEFAULT 0, is_active CHAR(1) NOT NULL DEFAULT 'Y',
  remark VARCHAR(1000), created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_code_item (
  item_id BIGINT PRIMARY KEY, category_code VARCHAR(64) NOT NULL,
  item_code VARCHAR(64) NOT NULL, item_name VARCHAR(128) NOT NULL,
  item_value VARCHAR(256), item_desc VARCHAR(512),
  display_order INTEGER NOT NULL DEFAULT 0, ext_json TEXT,
  is_active CHAR(1) NOT NULL DEFAULT 'Y', remark VARCHAR(1000),
  created_by VARCHAR(64) NOT NULL DEFAULT 'system',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(category_code, item_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_ai_llm_daily_usage (
  scope_key VARCHAR(32) PRIMARY KEY,
  business_date VARCHAR(10) NOT NULL,
  used_count INTEGER NOT NULL DEFAULT 0,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT ck_p_ai_llm_daily_usage_nonnegative CHECK (used_count >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_root_change_log (
  change_id BIGINT PRIMARY KEY, root_id BIGINT, root_abbr VARCHAR(64) NOT NULL,
  change_type VARCHAR(64) NOT NULL, change_summary VARCHAR(512),
  before_json TEXT, after_json TEXT,
  operator_name VARCHAR(64) NOT NULL DEFAULT 'system',
  change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE TABLE IF NOT EXISTS p_indicator_change_log (
  change_id BIGINT PRIMARY KEY, indicator_pk BIGINT, indicator_id VARCHAR(64) NOT NULL,
  change_type VARCHAR(64) NOT NULL, change_summary VARCHAR(512),
  before_json LONGTEXT, after_json LONGTEXT,
  operator_name VARCHAR(64) NOT NULL DEFAULT 'system',
  change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- Open repository modules: upstream, push, report, manual code tables, lineage.
CREATE TABLE IF NOT EXISTS p_upstream_system (
    system_pk BIGINT PRIMARY KEY,
    data_source_id BIGINT,
    system_id VARCHAR(64) NOT NULL UNIQUE,
    system_abbr VARCHAR(32) NOT NULL,
    system_name VARCHAR(256) NOT NULL,
    db_type VARCHAR(64) NOT NULL,
    host_name VARCHAR(256) NOT NULL,
    db_name VARCHAR(256),
    schema_name VARCHAR(256),
    status_code VARCHAR(32) NOT NULL DEFAULT 'enabled',
    owner_name VARCHAR(128),
    dept_name VARCHAR(128),
    system_desc VARCHAR(2000),
    unload_count INTEGER NOT NULL DEFAULT 0,
    unload_interval_minutes BIGINT,
    unload_start_time VARCHAR(5),
    unload_end_time VARCHAR(5),
    is_deleted CHAR(1) NOT NULL DEFAULT 'N',
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (data_source_id) REFERENCES p_data_source(source_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_upstream_system_data_source ON p_upstream_system (data_source_id);
CREATE INDEX idx_p_upstream_system_ix_01 ON p_upstream_system (status_code, db_type);
ALTER TABLE p_field_mapping_table ADD CONSTRAINT fk_p_field_mapping_table_upstream
  FOREIGN KEY (upstream_system_id) REFERENCES p_upstream_system(system_pk) ON DELETE RESTRICT;

CREATE TABLE IF NOT EXISTS p_upstream_unload_time (
    time_pk BIGINT PRIMARY KEY,
    system_pk BIGINT NOT NULL,
    unload_time VARCHAR(8) NOT NULL,
    display_order INTEGER NOT NULL DEFAULT 0,
    is_deleted CHAR(1) NOT NULL DEFAULT 'N',
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (system_pk, unload_time),
    FOREIGN KEY (system_pk) REFERENCES p_upstream_system(system_pk) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_upstream_unload_time_ix_01 ON p_upstream_unload_time (system_pk, display_order);

CREATE TABLE IF NOT EXISTS p_upstream_change_log (
    change_id BIGINT PRIMARY KEY,
    system_pk BIGINT,
    system_id VARCHAR(64) NOT NULL,
    change_type VARCHAR(64) NOT NULL,
    change_summary VARCHAR(512),
    before_json TEXT,
    after_json TEXT,
    operator_name VARCHAR(64) NOT NULL DEFAULT 'system',
    change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_upstream_change_log_ix_01 ON p_upstream_change_log (system_id, change_time);

CREATE TABLE IF NOT EXISTS p_push_system (
    system_id BIGINT PRIMARY KEY,
    master_system_id BIGINT,
    system_code VARCHAR(64) NOT NULL UNIQUE,
    system_name VARCHAR(256) NOT NULL,
    system_abbr VARCHAR(32) NOT NULL,
    protocol_type VARCHAR(32) NOT NULL,
    host_name VARCHAR(256) NOT NULL,
    port_no INTEGER NOT NULL,
    account_name VARCHAR(128),
    auth_type VARCHAR(64),
    contact_name VARCHAR(128),
    data_developer_contact_name VARCHAR(128),
    dept_name VARCHAR(128),
    system_desc VARCHAR(2000),
    status_code VARCHAR(32) NOT NULL DEFAULT 'enabled',
    importance_level_code VARCHAR(16) NOT NULL DEFAULT 'normal',
    latest_output_time VARCHAR(5),
    job_count INTEGER NOT NULL DEFAULT 0,
    is_deleted CHAR(1) NOT NULL DEFAULT 'N',
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (master_system_id) REFERENCES p_system(system_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_push_system_master ON p_push_system (master_system_id);
CREATE INDEX idx_p_push_system_ix_01 ON p_push_system (status_code, protocol_type, dept_name);

CREATE TABLE IF NOT EXISTS p_push_job (
    job_id BIGINT PRIMARY KEY,
    system_id BIGINT NOT NULL,
    job_code VARCHAR(128) NOT NULL,
    job_name VARCHAR(256) NOT NULL,
    source_path VARCHAR(1000),
    source_file_name VARCHAR(512),
    target_path VARCHAR(1000),
    target_file_name VARCHAR(512) NOT NULL,
    freq_desc VARCHAR(1000),
    freq_type VARCHAR(64),
    delimiter_code VARCHAR(32),
    encoding_type VARCHAR(64),
    row_count_desc VARCHAR(200),
    enabled_flag CHAR(1) NOT NULL DEFAULT 'Y',
    job_desc VARCHAR(2000),
    field_count INTEGER NOT NULL DEFAULT 0,
    is_deleted CHAR(1) NOT NULL DEFAULT 'N',
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (system_id, job_code),
    FOREIGN KEY (system_id) REFERENCES p_push_system(system_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_push_job_ix_01 ON p_push_job (system_id, enabled_flag, freq_type);
CREATE INDEX idx_p_push_job_ix_02 ON p_push_job (system_id, is_deleted, job_code);

CREATE TABLE IF NOT EXISTS p_push_job_field (
    field_id BIGINT PRIMARY KEY,
    job_id BIGINT NOT NULL,
    field_name VARCHAR(128) NOT NULL,
    field_cn_name VARCHAR(256) NOT NULL,
    field_order INTEGER NOT NULL DEFAULT 0,
    source_code VARCHAR(64),
    data_type VARCHAR(128) NOT NULL,
    field_meaning VARCHAR(2000),
    is_deleted CHAR(1) NOT NULL DEFAULT 'N',
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (job_id, field_name),
    FOREIGN KEY (job_id) REFERENCES p_push_job(job_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_push_job_field_ix_01 ON p_push_job_field (job_id, field_order);

CREATE TABLE IF NOT EXISTS p_push_change_log (
    change_id BIGINT PRIMARY KEY,
    system_id BIGINT,
    job_id BIGINT,
    object_type VARCHAR(32) NOT NULL,
    object_code VARCHAR(128) NOT NULL,
    change_type VARCHAR(64) NOT NULL,
    change_summary VARCHAR(1000),
    before_json LONGTEXT,
    after_json LONGTEXT,
    operator_name VARCHAR(64) NOT NULL DEFAULT 'system',
    change_time TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    trace_id VARCHAR(128)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_push_change_log_ix_01 ON p_push_change_log (system_id, change_time);
CREATE INDEX idx_p_push_change_log_ix_02 ON p_push_change_log (job_id, change_time);
CREATE INDEX idx_p_push_change_log_ix_03 ON p_push_change_log (object_type, object_code, change_time);

CREATE TABLE IF NOT EXISTS p_report_asset (
    report_pk BIGINT PRIMARY KEY,
    report_code VARCHAR(64) NOT NULL UNIQUE,
    report_name VARCHAR(256) NOT NULL,
    report_alias VARCHAR(256),
    report_type VARCHAR(64) NOT NULL,
    domain_name VARCHAR(128),
    freq_code VARCHAR(32),
    stat_period_code VARCHAR(32),
    date_caliber_code VARCHAR(32),
    date_caliber_other_desc VARCHAR(500),
    data_timeliness_code VARCHAR(32),
    data_timeliness_custom_desc VARCHAR(500),
    status_code VARCHAR(32) NOT NULL DEFAULT 'enabled',
    effective_date VARCHAR(10),
    expire_date VARCHAR(10),
    purpose_desc TEXT,
    stat_object_desc TEXT,
    stat_scope_desc TEXT,
    time_caliber_desc TEXT,
    filter_condition_desc TEXT,
    special_rule_desc TEXT,
    owner_dept_name VARCHAR(128) NOT NULL,
    owner_name VARCHAR(64) NOT NULL,
    maintainer_name VARCHAR(64),
    related_tables_json LONGTEXT NOT NULL,
    related_indicators_json LONGTEXT NOT NULL,
    remark_desc TEXT,
    is_deleted CHAR(1) NOT NULL DEFAULT 'N',
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_report_asset_ix_01 ON p_report_asset (status_code, report_type, domain_name);

CREATE TABLE IF NOT EXISTS p_manual_code_table (
    table_id BIGINT PRIMARY KEY,
    table_code VARCHAR(64) NOT NULL UNIQUE,
    table_name VARCHAR(128) NOT NULL,
    table_style VARCHAR(16) NOT NULL,
    owner_name VARCHAR(64),
    status_code VARCHAR(16) NOT NULL DEFAULT 'enabled',
    remark VARCHAR(1000),
    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(64) NOT NULL DEFAULT 'system',
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (table_style IN ('enum', 'dim', 'status', 'map', 'custom')),
    CHECK (status_code IN ('enabled', 'disabled'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_manual_code_table_filter ON p_manual_code_table (table_style, status_code, updated_at);

CREATE TABLE IF NOT EXISTS p_manual_code_registration (
    table_id BIGINT NOT NULL,
    asset_id BIGINT,
    governance_kind VARCHAR(24) NOT NULL,
    purpose TEXT NOT NULL,
    maintenance_source_kind VARCHAR(24) NOT NULL,
    maintenance_ref TEXT,
    maintainer_principal VARCHAR(128) NOT NULL,
    row_version INTEGER NOT NULL,
    PRIMARY KEY (table_id),
    CONSTRAINT uq_manual_reg_asset UNIQUE (asset_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_manual_reg_kind ON p_manual_code_registration (governance_kind, table_id);

CREATE TABLE IF NOT EXISTS p_manual_code_table_standard (
    standard_version_id BIGINT NOT NULL,
    table_id BIGINT NOT NULL,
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_manual_std_status ON p_manual_code_table_standard (table_id, status, standard_version_id);

CREATE TABLE IF NOT EXISTS p_lineage_snapshot (
    snapshot_id VARCHAR(128) PRIMARY KEY,
    generated_at TIMESTAMP NOT NULL,
    generator_name VARCHAR(128) NOT NULL,
    generator_version VARCHAR(64) NOT NULL,
    import_batch_id VARCHAR(128) NOT NULL UNIQUE,
    source_key VARCHAR(64),
    content_hash VARCHAR(64),
    ingestion_id VARCHAR(64),
    status_code VARCHAR(16) NOT NULL,
    generated_at_utc DATETIME(6),
    CHECK (status_code IN ('ACTIVE', 'INACTIVE'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_lineage_status ON p_lineage_snapshot (status_code);
CREATE TABLE IF NOT EXISTS p_lineage_node (
    snapshot_id VARCHAR(128) NOT NULL,
    node_id VARCHAR(256) NOT NULL,
    kind_code VARCHAR(32) NOT NULL,
    node_name VARCHAR(256) NOT NULL,
    display_name VARCHAR(512) NOT NULL,
    namespace_name VARCHAR(128) NOT NULL,
    attributes_json TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, node_id),
    FOREIGN KEY (snapshot_id) REFERENCES p_lineage_snapshot(snapshot_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_lineage_node_lookup ON p_lineage_node (snapshot_id, kind_code, node_name);
CREATE TABLE IF NOT EXISTS p_lineage_edge (
    snapshot_id VARCHAR(128) NOT NULL,
    edge_id VARCHAR(256) NOT NULL,
    source_node_id VARCHAR(256) NOT NULL,
    target_node_id VARCHAR(256) NOT NULL,
    kind_code VARCHAR(64) NOT NULL,
    evidence_type VARCHAR(64) NOT NULL,
    source_record_id VARCHAR(256) NOT NULL,
    evidence_description VARCHAR(1000) NOT NULL,
    confidence_code VARCHAR(16) NOT NULL,
    generated_at TIMESTAMP NOT NULL,
    diagnostics_json TEXT NOT NULL,
    generated_at_utc DATETIME(6),
    PRIMARY KEY (snapshot_id, edge_id),
    FOREIGN KEY (snapshot_id) REFERENCES p_lineage_snapshot(snapshot_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_p_lineage_edge_source ON p_lineage_edge (snapshot_id, source_node_id);
CREATE INDEX idx_p_lineage_impact_source ON p_lineage_edge (snapshot_id, kind_code, source_node_id, edge_id);
CREATE INDEX idx_p_lineage_edge_pair ON p_lineage_edge (snapshot_id, source_node_id, target_node_id);
CREATE INDEX idx_p_lineage_edge_target ON p_lineage_edge (snapshot_id, target_node_id);

CREATE TABLE IF NOT EXISTS p_recon_batch (
    batch_key VARCHAR(64) NOT NULL,
    generated_at VARCHAR(32) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    catalog_visible VARCHAR(1) NOT NULL,
    header_json TEXT NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX idx_p_recon_generated ON p_recon_batch (generated_at, batch_key);
CREATE TABLE IF NOT EXISTS p_recon_target (
    batch_key VARCHAR(64) NOT NULL,
    target_table VARCHAR(250) NOT NULL,
    summary_status VARCHAR(16) NOT NULL,
    asset_id INTEGER,
    PRIMARY KEY (batch_key, target_table)
);
CREATE TABLE IF NOT EXISTS p_recon_row (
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
CREATE INDEX idx_p_recon_target ON p_recon_row (batch_key, target_table, source_table);
CREATE INDEX idx_p_recon_status ON p_recon_row (batch_key, category, raw_status, is_public);

CREATE TABLE IF NOT EXISTS p_audit_batch (
    batch_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    generated_at VARCHAR(32) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    catalog_visible VARCHAR(1) NOT NULL,
    header_json TEXT NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX idx_p_audit_scope ON p_audit_batch (scope_key, generated_at, batch_key);
CREATE INDEX idx_p_audit_latest ON p_audit_batch (generated_at, batch_key);
CREATE TABLE IF NOT EXISTS p_audit_fact (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX idx_p_audit_release ON p_audit_fact (batch_key, is_public, issue_type);
CREATE INDEX idx_p_audit_target ON p_audit_fact (batch_key, target_table);
CREATE INDEX idx_p_audit_program ON p_audit_fact (batch_key, program);

CREATE TABLE IF NOT EXISTS p_lineage_coverage (
    batch_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    generated_at VARCHAR(32) NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    catalog_visible VARCHAR(1) NOT NULL,
    package_json TEXT NOT NULL,
    PRIMARY KEY (batch_key)
);
CREATE INDEX idx_p_cov_current ON p_lineage_coverage (generated_at, batch_key);
CREATE INDEX idx_p_cov_scope ON p_lineage_coverage (scope_key, generated_at, batch_key);

CREATE TABLE IF NOT EXISTS p_ref_candidate_scope (
    slot VARCHAR(1) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    config_json TEXT NOT NULL,
    PRIMARY KEY (slot)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS p_ref_candidate_release (
    batch_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    PRIMARY KEY (batch_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX idx_ref_release_scope ON p_ref_candidate_release (scope_key, batch_key);

CREATE TABLE IF NOT EXISTS p_ref_candidate_binding (
    batch_key VARCHAR(64) NOT NULL,
    table_key VARCHAR(250) NOT NULL,
    asset_id BIGINT NOT NULL,
    PRIMARY KEY (batch_key, table_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS p_ref_directory (
    scope_key VARCHAR(64) NOT NULL,
    format_version INTEGER NOT NULL,
    release_count BIGINT NOT NULL,
    source_count BIGINT NOT NULL,
    pair_count BIGINT NOT NULL,
    latest_error_json TEXT,
    PRIMARY KEY (scope_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS p_ref_source (
    candidate_key VARCHAR(64) NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    position_no BIGINT NOT NULL,
    source_schema VARCHAR(250) NOT NULL,
    source_name VARCHAR(250) NOT NULL,
    has_unbound VARCHAR(1) NOT NULL,
    relation_count BIGINT NOT NULL,
    PRIMARY KEY (candidate_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_ref_source_page ON p_ref_source (scope_key, position_no);

CREATE TABLE IF NOT EXISTS p_ref_pair (
    candidate_key VARCHAR(64) NOT NULL,
    position_no BIGINT NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    batch_key VARCHAR(64) NOT NULL,
    relation_id VARCHAR(64) NOT NULL,
    target_schema VARCHAR(250) NOT NULL,
    target_name VARCHAR(250) NOT NULL,
    has_conflict VARCHAR(1) NOT NULL,
    source_binding BIGINT,
    target_binding BIGINT,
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS p_ref_candidate_decision (
    candidate_key VARCHAR(64) NOT NULL,
    version INTEGER NOT NULL,
    scope_key VARCHAR(64) NOT NULL,
    source_table VARCHAR(250) NOT NULL,
    asset_id BIGINT NOT NULL,
    classification VARCHAR(24),
    reason VARCHAR(512) NOT NULL,
    evidence_revision VARCHAR(64) NOT NULL,
    evidence_version INTEGER NOT NULL,
    actor_id VARCHAR(64) NOT NULL,
    decided_at VARCHAR(32) NOT NULL,
    request_key VARCHAR(64) NOT NULL,
    request_hash VARCHAR(64) NOT NULL,
    PRIMARY KEY (candidate_key, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX idx_ref_decision_request ON p_ref_candidate_decision (candidate_key, request_key);
CREATE INDEX idx_ref_decision_scope ON p_ref_candidate_decision (scope_key, candidate_key, version);

CREATE TABLE IF NOT EXISTS p_ref_candidate_evidence (
    candidate_key VARCHAR(64) NOT NULL,
    version INTEGER NOT NULL,
    relation_id VARCHAR(64) NOT NULL,
    fact_id VARCHAR(256) NOT NULL,
    batch_key VARCHAR(64) NOT NULL,
    snapshot_id VARCHAR(128) NOT NULL,
    program_id VARCHAR(256) NOT NULL,
    target_table VARCHAR(250) NOT NULL,
    target_asset_id BIGINT NOT NULL,
    source_physical_hash VARCHAR(64) NOT NULL,
    target_physical_hash VARCHAR(64) NOT NULL,
    PRIMARY KEY (candidate_key, version, relation_id, fact_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS p_mapping_reference (
    reference_id VARCHAR(36) NOT NULL,
    field_pk BIGINT NOT NULL,
    table_id BIGINT NOT NULL,
    asset_id BIGINT NOT NULL,
    field_id BIGINT,
    standard_version_id BIGINT,
    source_role VARCHAR(24) NOT NULL,
    join_condition TEXT NOT NULL,
    processing_note TEXT NOT NULL,
    mapping_snapshot TEXT NOT NULL,
    status VARCHAR(16) NOT NULL,
    PRIMARY KEY (reference_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX idx_mapping_ref_field ON p_mapping_reference (field_pk, reference_id);
CREATE INDEX idx_mapping_ref_reg ON p_mapping_reference (table_id, field_id, standard_version_id);

CREATE TABLE IF NOT EXISTS p_governance_todo (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_todo_updated ON p_governance_todo (is_deleted, updated_at, todo_id);
CREATE INDEX idx_todo_mine ON p_governance_todo (assignee, is_deleted, updated_at, todo_id);
CREATE INDEX idx_todo_status ON p_governance_todo (is_deleted, status, updated_at, todo_id);
CREATE INDEX idx_todo_due ON p_governance_todo (is_deleted, due_date, todo_id);

CREATE TABLE IF NOT EXISTS p_governance_todo_asset (
    todo_id VARCHAR(36) NOT NULL,
    asset_type VARCHAR(16) NOT NULL,
    asset_pk BIGINT NOT NULL,
    active VARCHAR(1) NOT NULL,
    PRIMARY KEY (todo_id, asset_type, asset_pk),
    FOREIGN KEY (todo_id) REFERENCES p_governance_todo(todo_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_todo_asset ON p_governance_todo_asset (asset_type, asset_pk, todo_id);

CREATE TABLE IF NOT EXISTS p_governance_todo_event (
    todo_id VARCHAR(36) NOT NULL,
    row_version INTEGER NOT NULL,
    action VARCHAR(16) NOT NULL,
    actor VARCHAR(64) NOT NULL,
    reason TEXT NOT NULL,
    changes_json MEDIUMTEXT NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (todo_id, row_version),
    FOREIGN KEY (todo_id) REFERENCES p_governance_todo(todo_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS p_health_binding (
    binding_id VARCHAR(36) NOT NULL,
    catalog_id VARCHAR(64) NOT NULL,
    module VARCHAR(16) NOT NULL,
    asset_pk BIGINT NOT NULL,
    asset_key VARCHAR(256) NOT NULL,
    parent_pk BIGINT,
    parent_key VARCHAR(256),
    active VARCHAR(1) NOT NULL,
    PRIMARY KEY (binding_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_health_asset ON p_health_binding (module, asset_pk, active);
CREATE INDEX idx_health_parent ON p_health_binding (module, parent_pk, active);
CREATE INDEX idx_health_catalog_asset ON p_health_binding (catalog_id, module, asset_pk, active);

CREATE TABLE IF NOT EXISTS p_health_report (
    report_id VARCHAR(36) NOT NULL,
    catalog_id VARCHAR(64) NOT NULL,
    subject VARCHAR(64) NOT NULL,
    source VARCHAR(16) NOT NULL,
    policy_revision BIGINT NOT NULL,
    title VARCHAR(160) NOT NULL,
    summary TEXT NOT NULL,
    coverage_json TEXT NOT NULL,
    checked_at DATETIME NOT NULL,
    PRIMARY KEY (report_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_health_checked ON p_health_report (checked_at, report_id);
CREATE INDEX idx_health_subject ON p_health_report (catalog_id, subject, checked_at, report_id);

CREATE TABLE IF NOT EXISTS p_health_finding (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_health_binding ON p_health_finding (binding_id, report_id);
CREATE INDEX idx_health_finding ON p_health_finding (finding_key, checked_at, report_id);

CREATE TABLE IF NOT EXISTS p_health_tracking (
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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_health_tracking ON p_health_tracking (binding_id);

CREATE TABLE IF NOT EXISTS p_health_receipt (
    receipt_key VARCHAR(64) NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    report_id VARCHAR(36) NOT NULL,
    result_json MEDIUMTEXT NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (receipt_key),
    FOREIGN KEY (report_id) REFERENCES p_health_report(report_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
