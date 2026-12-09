// AntV Infographic SSR 验证脚本：读取 dsl/*.dsl，输出原始 SVG 到 out/raw/。
// 需要 Node + npm install --ignore-scripts；不执行上游安装脚本。
const fs = require("fs");
const path = require("path");
const { renderToString } = require("@antv/infographic/ssr");

const dslDir = path.join(__dirname, "dsl");
const outDir = path.join(__dirname, "out", "raw");
fs.mkdirSync(outDir, { recursive: true });

(async () => {
  const files = fs.readdirSync(dslDir).filter((f) => f.endsWith(".dsl")).sort();
  for (const file of files) {
    const name = path.basename(file, ".dsl");
    const dsl = fs.readFileSync(path.join(dslDir, file), "utf-8");
    try {
      const svg = await renderToString(dsl);
      fs.writeFileSync(path.join(outDir, `${name}.svg`), svg, "utf-8");
      console.log(`${name}: ok ${Buffer.byteLength(svg)} bytes`);
    } catch (err) {
      console.error(`${name}: FAILED ${err && err.message ? err.message : err}`);
      process.exitCode = 1;
    }
  }
})();
