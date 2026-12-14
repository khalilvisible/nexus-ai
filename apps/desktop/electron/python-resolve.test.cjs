const assert = require("node:assert/strict");
const { test } = require("node:test");

const { resolvePythonCommand } = require("./python-resolve.cjs");

function fakeProbe(behavior) {
  return (command, args) => behavior(command, args);
}

test("NEXUS_PYTHON override wins without probing", () => {
  const resolved = resolvePythonCommand({
    env: { NEXUS_PYTHON: "C:/tools/python.exe" },
    platform: "win32",
    probe: () => {
      throw new Error("probe must not be called");
    },
  });
  assert.deepEqual(resolved, { command: "C:/tools/python.exe", args: [] });
});

test("Windows: py launcher is used when python is the Store stub", () => {
  const resolved = resolvePythonCommand({
    env: {},
    platform: "win32",
    probe: fakeProbe((command) =>
      command === "py" ? { status: 0 } : { status: 49 },
    ),
  });
  assert.deepEqual(resolved, { command: "py", args: ["-3"] });
});

test("Windows: working python beats a broken py launcher", () => {
  const resolved = resolvePythonCommand({
    env: {},
    platform: "win32",
    probe: fakeProbe((command) =>
      command === "python" ? { status: 0 } : { status: 1 },
    ),
  });
  assert.deepEqual(resolved, { command: "python", args: [] });
});

test("Windows: falls back to python when no candidate answers", () => {
  const resolved = resolvePythonCommand({
    env: {},
    platform: "win32",
    probe: () => ({ status: 9009 }),
  });
  assert.deepEqual(resolved, { command: "python", args: [] });
});

test("POSIX: python3 first, python as fallback, probe errors skipped", () => {
  const resolved = resolvePythonCommand({
    env: {},
    platform: "linux",
    probe: fakeProbe((command) => {
      if (command === "python3") {
        throw new Error("spawn ENOENT");
      }
      return { status: 0 };
    }),
  });
  assert.deepEqual(resolved, { command: "python", args: [] });
});
