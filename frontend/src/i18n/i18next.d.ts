import "i18next";

import type apiAsset from "./locales/zh-CN/apiAsset.json" with { "resolution-mode": "import" };
import type auth from "./locales/zh-CN/auth.json" with { "resolution-mode": "import" };
import type common from "./locales/zh-CN/common.json" with { "resolution-mode": "import" };
import type dictionary from "./locales/zh-CN/dictionary.json" with { "resolution-mode": "import" };
import type fieldMapping from "./locales/zh-CN/fieldMapping.json" with { "resolution-mode": "import" };
import type governanceTodos from "./locales/zh-CN/governanceTodos.json" with { "resolution-mode": "import" };
import type indicator from "./locales/zh-CN/indicator.json" with { "resolution-mode": "import" };
import type lineage from "./locales/zh-CN/lineage.json" with { "resolution-mode": "import" };
import type manualGovernance from "./locales/zh-CN/manualGovernance.json" with { "resolution-mode": "import" };
import type navigation from "./locales/zh-CN/navigation.json" with { "resolution-mode": "import" };
import type push from "./locales/zh-CN/push.json" with { "resolution-mode": "import" };
import type report from "./locales/zh-CN/report.json" with { "resolution-mode": "import" };
import type upstream from "./locales/zh-CN/upstream.json" with { "resolution-mode": "import" };
import type warehouse from "./locales/zh-CN/warehouse.json" with { "resolution-mode": "import" };

type DeepStringify<T> = {
  [Key in keyof T]: T[Key] extends string ? string : T[Key] extends object ? DeepStringify<T[Key]> : T[Key];
};

declare module "i18next" {
  interface CustomTypeOptions {
    defaultNS: "common";
    resources: {
      common: DeepStringify<typeof common>;
      dictionary: DeepStringify<typeof dictionary>;
      fieldMapping: DeepStringify<typeof fieldMapping>;
      lineage: DeepStringify<typeof lineage>;
      navigation: DeepStringify<typeof navigation>;
      auth: DeepStringify<typeof auth>;
      warehouse: DeepStringify<typeof warehouse>;
      governanceTodos: DeepStringify<typeof governanceTodos>;
      indicator: DeepStringify<typeof indicator>;
      report: DeepStringify<typeof report>;
      apiAsset: DeepStringify<typeof apiAsset>;
      upstream: DeepStringify<typeof upstream>;
      push: DeepStringify<typeof push>;
      manualGovernance: DeepStringify<typeof manualGovernance>;
    };
    returnNull: false;
  }
}
