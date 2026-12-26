// Execute the actual vendored-page bridge with a controlled fake renderer.
// Tests message ordering/error propagation only; not WebGL, pixels or GUI acceptance.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(process.argv[2] || path.join(__dirname, "../MeowLauncher.WinUI/Assets/skinviewer/index.html"), "utf8");
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].at(-1)?.[1];
assert.ok(script, "actual local skin bridge script must exist");

function harness({ failBoot = false } = {}) {
  const messages = [];
  const counters = { rendered: 0, renderFails: false, rejectSkin: false, gate: null };
  class FixtureViewer {
    constructor() {
      if (failBoot) throw Error("fixture WebGL unavailable");
      this.globalLight = {};
      this.cameraLight = {};
      this.controls = {};
      this.playerObject = { rotation: {}, skin: {} };
      this.renderer = { setClearColor() {}, setClearAlpha() {}, domElement: { style: {} } };
    }
    setSize() {}
    loadSkin() {
      if (counters.rejectSkin) return Promise.reject(Error("fixture load failed"));
      return counters.gate || Promise.resolve();
    }
    loadCape() { return Promise.resolve(); }
    render() {
      if (counters.renderFails) throw Error("fixture render failed");
      counters.rendered++;
    }
  }
  const canvas = { clientWidth: 320, clientHeight: 240, addEventListener() {}, toDataURL() { return "fixture-png-sentinel"; } };
  const window = { devicePixelRatio: 1, addEventListener() {},
    chrome: { webview: { postMessage(message) { messages.push({ ...JSON.parse(message), renderCount: counters.rendered }); } } } };
  vm.runInNewContext(script, { window, document: { getElementById: () => canvas },
    skinview3d: { SkinViewer: FixtureViewer }, Promise, setTimeout }, { filename: "skinviewer/index.html" });
  return { window, messages, counters };
}
const settle = () => new Promise(resolve => setImmediate(resolve));
async function main() {
  let h = harness();
  assert.equal(h.messages[0].type, "ready");
  let complete;
  h.counters.gate = new Promise(resolve => { complete = resolve; });
  h.window.setSkin("fixture-local-skin", false, "", 25, 42);
  await settle();
  assert.ok(!h.messages.some(m => m.type === "skin-applied"), "no acknowledgement before skin load");
  complete();
  await settle();
  const applied = h.messages.find(m => m.type === "skin-applied");
  assert.equal(applied.id, 42);
  assert.ok(applied.renderCount > 0, "ack only after render call succeeds");
  console.log("PASS matching skin id acknowledged after successful render");

  h = harness();
  h.counters.rejectSkin = true;
  h.window.setSkin("fixture-bad-skin", false, "", 25, 73);
  await settle();
  assert.equal(h.messages.find(m => m.type === "error").id, 73);
  assert.ok(!h.messages.some(m => m.type === "skin-applied"));
  console.log("PASS load failure never reports readiness");

  h = harness();
  h.counters.renderFails = true;
  h.window.setSkin("fixture-failed-render", false, "", 25, 74);
  await settle();
  assert.equal(h.messages.find(m => m.type === "error").id, 74);
  assert.ok(!h.messages.some(m => m.type === "skin-applied"));
  console.log("PASS render failure never reports readiness");

  h = harness({ failBoot: true });
  assert.ok(h.messages.some(m => m.type === "error"));
  assert.ok(!h.messages.some(m => m.type === "ready"));
  console.log("PASS viewer init failure reports an error");

  h = harness();
  h.window.renderPng({ skin: "fixture-local-skin" }, 95);
  await settle();
  assert.deepEqual(h.messages.find(m => m.type === "png"),
    { type: "png", id: 95, data: "fixture-png-sentinel", renderCount: 1 });
  console.log("PASS existing offscreen PNG bridge contract");
}
main().catch(err => { console.error(err); process.exitCode = 1; });
