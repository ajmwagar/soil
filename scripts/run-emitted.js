#!/usr/bin/env node
// Invoke an emitted Soil compiler module's exported wasm/compile-source.
// This deliberately does not use a seed compiler: the module under test is the
// emitted artifact. Node's default Wasm stack is too small for the self-hosted
// compiler's non-tail list walk, so the caller passes --stack-size.
const fs = require('fs');
(async () => {
  const [modulePath, sourcePath, outputPath] = process.argv.slice(2);
  const wasm = await WebAssembly.instantiate(fs.readFileSync(modulePath));
  const e = wasm.instance.exports;
  const src = fs.readFileSync(sourcePath, 'utf8');
  const source = e['rt/string-new'](BigInt(src.length));
  for (let i = 0; i < src.length; i++) {
    e['rt/string-set'](source, BigInt(i), BigInt(src.charCodeAt(i)));
  }
  const result = e['wasm/compile-source'](source);
  const bytes = [];
  let cursor = result;
  while (e['rt/nil?'](cursor) === 0n) {
    bytes.push(Number(e['rt/unint'](e['rt/car'](cursor))));
    cursor = e['rt/cdr'](cursor);
  }
  fs.writeFileSync(outputPath, Buffer.from(bytes));
  console.error(`emitted ${bytes.length} bytes`);
})().catch((error) => {
  console.error(String(error && error.stack || error));
  process.exit(1);
});
