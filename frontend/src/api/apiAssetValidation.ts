import type { TFunction } from 'i18next';
import { i18n } from '../i18n/index.ts';
import { RemoteDiagnosticError } from './http.ts';
import { remoteDiagnosticMessage } from '../utils/remoteDiagnosticMessage.ts';
import type {
  ApiAssetParam,
  ApiAssetRelation,
  ApiAssetResponseField,
} from '../data/apiAssets.ts';

export interface ApiAssetFormValues {
  version?: string;
  type?: string;
  maintainerName?: string;
  description?: string;
  remark?: string;
  code: string;
  name: string;
  method: string;
  path: string;
  status: string;
  ownerDept: string;
  ownerName: string;
  downstreamSystemId: string | number | null | undefined;
  params: readonly ApiAssetParam[];
  responseFields: readonly ApiAssetResponseField[];
  relations: readonly ApiAssetRelation[];
}

export interface ApiAssetValidationSystem {
  id: number;
  status: string;
}

export type ApiAssetFieldErrors = Record<string, string>;

export interface ApiAssetSaveFailure {
  summary: string;
  fieldErrors: ApiAssetFieldErrors;
}

type Translate = TFunction<'apiAsset'>;
const contractTranslation = i18n.getFixedT('zh-CN', 'apiAsset');

// Keep validation decisions in state and resolve their labels in the current language.
type Issue = (t: Translate) => string;
export type ApiAssetFieldIssues = Record<string, Issue>;

export function displayApiAssetIssues(issues: ApiAssetFieldIssues, t: Translate): ApiAssetFieldErrors {
  return Object.fromEntries(Object.entries(issues).map(([field, describe]) => [field, describe(t)]));
}

const API_CODE_PATTERN = /^[A-Z][A-Z0-9_-]{2,63}$/;
const API_METHODS = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS']);
const PARAM_LOCATIONS = new Set(['query', 'path', 'header', 'body']);
const RELATION_TYPES = new Set(['table', 'indicator', 'system']);
const TEXT_LIMITS = { name: 256, path: 512, version: 64, type: 64, ownerDept: 128, ownerName: 64, maintainerName: 64, description: 2000, remark: 2000 } as const;

export function apiAssetFormIssues(
  form: ApiAssetFormValues,
  systems: readonly ApiAssetValidationSystem[],
): ApiAssetFieldIssues {
  const errors: ApiAssetFieldIssues = {};
  const code = form.code.trim().toUpperCase();
  if (!API_CODE_PATTERN.test(code)) {
    errors['code'] = (t) => t('validation.code');
  }
  if (!form.name.trim()) errors['name'] = (t) => t('validation.name');
  if (!API_METHODS.has(form.method.trim().toUpperCase())) {
    errors['method'] = (t) => t('validation.method');
  }
  if (!form.path.trim().startsWith('/')) errors['path'] = (t) => t('validation.path');
  if (!['enabled', 'disabled'].includes(form.status.trim())) {
    errors['status'] = (t) => t('validation.status');
  }
  if (!form.ownerDept.trim()) errors['ownerDept'] = (t) => t('validation.ownerDept');
  if (!form.ownerName.trim()) errors['ownerName'] = (t) => t('validation.ownerName');
  for (const [field, limit] of Object.entries(TEXT_LIMITS)) {
    const value = form[field as keyof typeof TEXT_LIMITS];
    if (value && Array.from(value.trim()).length > limit) {
      errors[field] = (t) => t('validation.maxLength', { field: localizedApiAssetFieldLabel(field, t), limit });
    }
  }

  const systemId = Number(form.downstreamSystemId);
  if (
    !String(form.downstreamSystemId ?? '').trim() ||
    !Number.isInteger(systemId) ||
    !systems.some((system) => system.id === systemId && system.status === 'enabled')
  ) {
    errors['systemId'] = (t) => t('validation.systemId');
  }

  const paramKeys = new Set<string>();
  form.params.forEach((row, index) => {
    const prefix = `params.${index}`;
    if (!row.name.trim()) errors[`${prefix}.name`] = (t) => t('validation.paramName', { row: index + 1 });
    if (!PARAM_LOCATIONS.has(row.in.trim())) {
      errors[`${prefix}.in`] = (t) => t('validation.paramLocation', { row: index + 1 });
    }
    if (!row.dataType.trim()) errors[`${prefix}.dataType`] = (t) => t('validation.paramType', { row: index + 1 });
    const key = JSON.stringify([row.name.trim(), row.in.trim()]);
    if (paramKeys.has(key)) errors[prefix] = (t) => t('validation.paramDuplicate', { row: index + 1 });
    paramKeys.add(key);
  });

  const responseNames = new Set<string>();
  form.responseFields.forEach((row, index) => {
    const prefix = `responseFields.${index}`;
    if (!row.name.trim()) errors[`${prefix}.name`] = (t) => t('validation.responseName', { row: index + 1 });
    if (!row.dataType.trim()) errors[`${prefix}.dataType`] = (t) => t('validation.responseType', { row: index + 1 });
    if (responseNames.has(row.name.trim())) errors[prefix] = (t) => t('validation.responseDuplicate', { row: index + 1 });
    responseNames.add(row.name.trim());
  });

  form.relations.forEach((row, index) => {
    if (!RELATION_TYPES.has(row.type.trim()) || !row.targetCode.trim()) {
      errors[`relations.${index}`] = (t) => t('validation.incompleteRelation', { row: index + 1 });
    }
  });

  return errors;
}

export function validateApiAssetForm(
  form: ApiAssetFormValues,
  systems: readonly ApiAssetValidationSystem[],
): ApiAssetFieldErrors {
  return displayApiAssetIssues(apiAssetFormIssues(form, systems), contractTranslation);
}

const API_FIELD_ERRORS: Record<string, Issue> = {
  code: (t) => t('validation.serverCode'),
  name: (t) => t('validation.name'),
  method: (t) => t('validation.method'),
  path: (t) => t('validation.path'),
  status: (t) => t('validation.status'),
  ownerDept: (t) => t('validation.ownerDept'),
  ownerName: (t) => t('validation.ownerName'),
  systemId: (t) => t('validation.systemId'),
  body: (t) => t('validation.body'),
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value));
}

function rowFieldErrors(
  field: string,
  form: ApiAssetFormValues,
): ApiAssetFieldIssues | null {
  const match = /^(params|responseFields)\[(\d+)\]$/.exec(field);
  if (match) {
    const kind = match[1] as 'params' | 'responseFields';
    const index = Number(match[2]);
    const row = kind === 'params' ? form.params[index] : form.responseFields[index];
    if (!row) return { [`${kind}.${index}`]: (t) => t('validation.rejectedRow', { row: index + 1 }) };

    const errors: ApiAssetFieldIssues = {};
    if (!row.name.trim()) {
      errors[`${kind}.${index}.name`] = kind === 'params'
        ? (t) => t('validation.paramName', { row: index + 1 })
        : (t) => t('validation.responseName', { row: index + 1 });
    }
    if (kind === 'params' && !PARAM_LOCATIONS.has((row as ApiAssetParam).in.trim())) {
      errors[`${kind}.${index}.in`] = (t) => t('validation.paramLocation', { row: index + 1 });
    }
    if (!row.dataType.trim()) {
      errors[`${kind}.${index}.dataType`] = kind === 'params'
        ? (t) => t('validation.paramType', { row: index + 1 })
        : (t) => t('validation.responseType', { row: index + 1 });
    }
    return Object.keys(errors).length ? errors : {
      [`${kind}.${index}`]: (t) => t('validation.invalidRow', { row: index + 1 }),
    };
  }

  const relationMatch = /^relations\[(\d+)\]$/.exec(field);
  if (!relationMatch) return null;
  const index = Number(relationMatch[1]);
  const relation = form.relations[index];
  if (!relation || !RELATION_TYPES.has(relation.type.trim()) || !relation.targetCode.trim()) {
    return { [`relations.${index}`]: (t) => t('validation.selectRelation', { row: index + 1 }) };
  }
  return {
    [`relations.${index}`]: (t) => t('validation.invalidRelation', { row: index + 1 }),
  };
}

function validationFieldErrors(
  details: unknown,
  form: ApiAssetFormValues,
): ApiAssetFieldIssues {
  const fieldErrors: ApiAssetFieldIssues = {};
  if (!Array.isArray(details)) return fieldErrors;

  for (const detail of details) {
    const field = typeof detail === 'string'
      ? ''
      : isRecord(detail) && typeof detail['field'] === 'string'
        ? detail['field'].trim()
        : '';
    if (!field) {
      fieldErrors['form'] = (t) => t('validation.form');
      continue;
    }
    if (isRecord(detail) && detail['code'] === 'max_length' && Object.hasOwn(TEXT_LIMITS, field)) {
      fieldErrors[field] = (t) => t('validation.maxLength', { field: localizedApiAssetFieldLabel(field, t), limit: TEXT_LIMITS[field as keyof typeof TEXT_LIMITS] });
      continue;
    }
    const rowErrors = rowFieldErrors(field, form);
    if (rowErrors) {
      Object.assign(fieldErrors, rowErrors);
      continue;
    }
    const mappedError = API_FIELD_ERRORS[field];
    if (Object.prototype.hasOwnProperty.call(API_FIELD_ERRORS, field) && mappedError !== undefined) {
      fieldErrors[field] = mappedError;
    } else {
      fieldErrors['form'] = (t) => t('validation.form');
    }
  }
  return fieldErrors;
}

export function apiAssetSaveIssues(
  error: unknown,
  form: ApiAssetFormValues,
): { summary: Issue; fieldErrors: ApiAssetFieldIssues } {
  const errorRecord = isRecord(error) ? error : {};
  const status = typeof errorRecord['status'] === 'number' ? errorRecord['status'] : undefined;
  const payload = isRecord(errorRecord['payload']) ? errorRecord['payload'] : {};
  const envelope = isRecord(payload['error']) ? payload['error'] : {};
  const code = typeof envelope['code'] === 'string' ? envelope['code'] : '';
  const details = envelope['details'];

  if (status === 401) {
    return { summary: (t) => t('failure.session'), fieldErrors: {} };
  }
  if (status === 403) {
    return { summary: (t) => t('failure.permission'), fieldErrors: {} };
  }
  if (status === 409 && code === 'API_ASSET_ALREADY_EXISTS') {
    return {
      summary: (t) => t('failure.duplicate'),
      fieldErrors: { code: (t) => t('validation.duplicateCode') },
    };
  }
  if (status === 422 && code === 'API_ASSET_VALIDATION_FAILED') {
    const fieldErrors = validationFieldErrors(details, form);
    return {
      summary: Object.keys(fieldErrors).length
        ? (t) => t('failure.fields')
        : (t) => t('failure.validation'),
      fieldErrors,
    };
  }
  if (status === 409) {
    return { summary: (t) => t('failure.conflict'), fieldErrors: {} };
  }
  if (status !== undefined && status >= 500) {
    return { summary: (t) => t('failure.service'), fieldErrors: {} };
  }
  if (status === 404) {
    return { summary: (t) => t('failure.missing'), fieldErrors: {} };
  }
  if (status === 422 || code === 'VALIDATION_ERROR') {
    return { summary: (t) => t('failure.format'), fieldErrors: {} };
  }
  if (status !== undefined) {
    return { summary: (t) => t('failure.http', { status }), fieldErrors: {} };
  }

  if (error instanceof RemoteDiagnosticError && error.diagnostic.code === 'timeout') {
    return { summary: (t) => remoteDiagnosticMessage(error, t), fieldErrors: {} };
  }
  if (error instanceof Error && /^接口请求超时/.test(error.message)) {
    return { summary: () => error.message, fieldErrors: {} };
  }
  if (error instanceof TypeError || (error instanceof Error && /failed to fetch|network error/i.test(error.message))) {
    return { summary: (t) => t('failure.network'), fieldErrors: {} };
  }
  if (error instanceof Error && error.message === 'API 编码已存在') {
    return {
      summary: (t) => t('failure.duplicate'),
      fieldErrors: { code: (t) => t('validation.duplicateCode') },
    };
  }
  return { summary: (t) => t('failure.save'), fieldErrors: {} };
}

export function normalizeApiAssetSaveFailure(
  error: unknown,
  form: ApiAssetFormValues,
): ApiAssetSaveFailure {
  const failure = apiAssetSaveIssues(error, form);
  return { summary: failure.summary(contractTranslation), fieldErrors: displayApiAssetIssues(failure.fieldErrors, contractTranslation) };
}

const fieldKeys = [
  'code', 'name', 'method', 'path', 'status', 'ownerDept', 'ownerName', 'version',
  'type', 'maintainerName', 'description', 'remark', 'systemId', 'form',
] as const;

export function apiAssetFieldLabel(field: string): string {
  return localizedApiAssetFieldLabel(field, contractTranslation);
}

export function localizedApiAssetFieldLabel(field: string, t: Translate): string {
  if (field === 'body') return t('fields.form');
  const key = fieldKeys.find((candidate) => candidate === field);
  if (key) return t(`fields.${key}`);
  const row = /^(params|responseFields)\.(\d+)(?:\.(name|in|dataType))?$/.exec(field);
  if (row) {
    const section = t(row[1] === 'params' ? 'rows.params' : 'rows.responseFields');
    const column = row[3];
    const values = { section, row: Number(row[2]) + 1 };
    return column === 'name' || column === 'in' || column === 'dataType'
      ? t('validation.rowColumn', { ...values, column: t(`rows.${column}`) })
      : t('validation.row', values);
  }
  const relation = /^relations\.(\d+)$/.exec(field);
  return relation ? t('validation.relation', { row: Number(relation[1]) + 1 }) : field;
}
