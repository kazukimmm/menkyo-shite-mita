// openapi.yaml（正本）から画面側の型 apps/web/src/api/schema.gen.ts を作る。
//   node scripts/generate.mjs          … 作り直す
//   node scripts/generate.mjs --check  … 生成物が古ければ失敗する（make lint で使う）
import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const source = new URL("../openapi.yaml", import.meta.url);
const target = new URL("../../../apps/web/src/api/schema.gen.ts", import.meta.url);

const header = [
  "// このファイルは自動生成です。手で直さないでください。",
  "// 正本: packages/contracts/openapi.yaml → 作り直し: make generate",
  "",
].join("\n");

// 既定値のある項目も、送る側（入力）では省略できるままにする
const body = astToString(await openapiTS(source, { defaultNonNullable: false }));
const generated = header + body;

if (process.argv.includes("--check")) {
  const current = await readFile(target, "utf8").catch(() => "");
  if (current.replace(/\r\n/g, "\n") !== generated) {
    console.error(
      `生成した型が openapi.yaml と合っていません：${fileURLToPath(target)}\n` +
        "make generate を実行してください。",
    );
    process.exit(1);
  }
  console.log("生成した型は openapi.yaml と一致しています。");
} else {
  await writeFile(target, generated, "utf8");
  console.log(`生成しました：${fileURLToPath(target)}`);
}
