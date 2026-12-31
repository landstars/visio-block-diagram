#!/usr/bin/env node
// ELK 桥接进程：stdin 收 {graph, options}，stdout 回 {ok, layout} / {ok:false, error}。
// 用 elkjs（Eclipse Layout Kernel 的 JS 移植，layered + 正交布线）做全局布局。
"use strict";
let ELK = null;
try {
  ELK = require("elkjs/lib/elk.bundled.js");
} catch (e) {
  try { ELK = require("elkjs"); } catch (e2) {
    process.stdout.write(JSON.stringify({ ok: false, error: "elkjs 未安装: " + e2.message }));
    process.exit(0);
  }
}
const chunks = [];
process.stdin.on("data", (c) => chunks.push(c));
process.stdin.on("end", () => {
  let req;
  try {
    req = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch (e) {
    process.stdout.write(JSON.stringify({ ok: false, error: "输入 JSON 解析失败: " + e.message }));
    process.exit(0);
  }
  try {
    const elk = new ELK();
    const graph = req.graph || {};
    graph.layoutOptions = Object.assign({}, req.options || {}, graph.layoutOptions || {});
    const t0 = Date.now();
    elk.layout(graph).then((r) => {
      process.stdout.write(JSON.stringify({ ok: true, layout: r, ms: Date.now() - t0 }));
    }).catch((e) => {
      process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.message) || e) }));
    });
  } catch (e) {
    process.stdout.write(JSON.stringify({ ok: false, error: String((e && e.message) || e) }));
  }
});
