import type { TFunction } from 'i18next';
import { normalizeApiError, type NormalizedApiErrorKind } from '../../api/errorNormalizer.ts';
import { clearFormFieldErrorEntry, mapApiFormFieldErrors } from '../../utils/formFieldErrorMapping.ts';

type ValidationKey =
  | 'usernameRequired' | 'usernameLength' | 'usernameControls' | 'displayNameRequired'
  | 'categoryRequired' | 'paramCodeRequired' | 'paramNameRequired' | 'paramValueRequired'
  | 'menuCodeRequired' | 'menuCodeFormat' | 'menuNameRequired' | 'orderInvalid'
  | 'roleCodeRequired' | 'roleCodeFormat' | 'roleNameRequired';

export type SystemFormIssue = { field: string } & (
  | { source: 'client'; key: ValidationKey }
  | { source: 'api'; kind: NormalizedApiErrorKind; status: number | undefined }
);

export function systemClientIssue(field: string, key: ValidationKey): SystemFormIssue {
  return { field, source: 'client', key };
}

export function systemApiIssues(error: unknown, fields: readonly string[]): SystemFormIssue[] {
  const { kind, status } = normalizeApiError(error);
  // Reuse the established safe mapping and allowed destinations, not its pre-rendered copy.
  return mapApiFormFieldErrors(error, fields).map(({ field }) => ({ field, source: 'api', kind, status }));
}

export function clearSystemIssue(issues: readonly SystemFormIssue[], field: string): SystemFormIssue[] {
  const entries = issues.map((issue) => ({ field: issue.field, message: issue.field }));
  const retained = new Set(clearFormFieldErrorEntry(entries, field).map((entry) => entry.field));
  return issues.filter((issue) => retained.has(issue.field));
}

export function presentSystemIssues(issues: readonly SystemFormIssue[], t: TFunction<'common'>) {
  return issues.map((issue) => {
    if (issue.source === 'client') return { field: issue.field, message: t(`systemFeedback.validation.${issue.key}`) };
    const key = issue.field !== 'form' && issue.kind === 'validation' ? 'fieldValidation'
      : issue.field !== 'form' && issue.kind === 'conflict' ? 'fieldConflict'
      : issue.kind === 'http' && issue.status !== undefined ? 'httpStatus'
      : issue.kind;
    return { field: issue.field, message: t(`systemFeedback.api.${key}`, { status: issue.status }) };
  });
}
