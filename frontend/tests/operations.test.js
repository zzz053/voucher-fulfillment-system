import test from "node:test";
import assert from "node:assert/strict";

let component;
globalThis.Vue = { component(name, definition) { component = definition; } };
await import("../scripts/operations.js");
delete globalThis.Vue;

test("late administrator capability cannot restore privileges after logout", async () => {
  let finish;
  const vm = { ...component.data(), api: () => new Promise(resolve => { finish = resolve; }) };
  const watcher = component.watch.user.handler;
  const pending = watcher.call(vm, { id: "admin" });
  vm.report = { internal: true };
  vm.tasks = [{ reason: "internal" }];
  await watcher.call(vm, null);
  finish({ data: { can_create_voucher: true } });
  await pending;
  assert.equal(vm.canManage, false);
  assert.equal(vm.report, null);
  assert.deepEqual(vm.tasks, []);
});

test("late inspection results from the previous account are discarded", async () => {
  let finish;
  const response = new Promise(resolve => { finish = resolve; });
  const vm = { ...component.data(), voucherId: "123", api: () => response };
  const pending = component.methods.inspect.call(vm);
  await component.watch.user.handler.call(vm, null);
  finish({ data: [] });
  await pending;
  assert.equal(vm.report, null);
  assert.deepEqual(vm.tasks, []);
  assert.equal(vm.message, "");
});
