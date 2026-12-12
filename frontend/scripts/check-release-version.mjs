import { readPinnedRelease } from "./release-metadata.mjs";

const pin = await readPinnedRelease();
const expected = process.argv[2];
if (expected && (expected !== pin.productVersion || expected !== pin.websiteVersion)) {
  throw new Error("Release sync did not produce the requested product and website versions");
}
console.log("Verified package.json and both root lock versions against", pin.productVersion);
