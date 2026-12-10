import type dictionary from "../i18n/locales/zh-CN/dictionary.json" with { "resolution-mode": "import" };

type ClientErrorKey = `client.${keyof typeof dictionary.manualCodeTable.client}`
  | "validation.entryName" | "validation.entryNameLength" | "validation.entryDescriptionLength";

export class ManualCodeTableClientError extends Error {
  readonly key: ClientErrorKey;
  readonly value: string | undefined;

  constructor(key: ClientErrorKey, message: string, value?: string) {
    super(message);
    this.key = key;
    this.value = value;
  }
}
