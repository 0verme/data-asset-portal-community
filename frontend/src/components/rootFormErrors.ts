import type { FormFieldErrors } from "../ui/formErrors.ts";
import { i18n } from "../i18n/index.ts";
import { isValidRootAbbr } from "../utils/rootValidation.ts";

export interface RootFormValidationValues {
  abbr: string;
  cn: string;
}

/** Keep local RootEditor validation keyed to the fields rendered by the editor. */
export function validateRootForm(
  form: RootFormValidationValues,
  existingAbbrs: readonly string[],
  oldAbbr = "",
  t = i18n.getFixedT(null, "dictionary"),
): FormFieldErrors {
  const errors: Record<string, string> = {};
  const normalizedAbbr = form.abbr.trim();

  if (!normalizedAbbr) {
    errors["abbr"] = t("editor.abbrRequired");
  } else if (!isValidRootAbbr(form.abbr)) {
    errors["abbr"] = t("editor.abbrInvalid");
  } else if (existingAbbrs.some((item) => item === normalizedAbbr && item !== oldAbbr)) {
    errors["abbr"] = t("editor.abbrExists", { abbr: normalizedAbbr });
  }

  if (!form.cn.trim()) errors["cn"] = t("editor.nameRequired");
  return errors;
}
