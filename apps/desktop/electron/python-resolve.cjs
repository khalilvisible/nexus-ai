const { spawnSync } = require("node:child_process");

// Python executable resolution for dev-mode backend spawning.
//
// Bare `python` on Windows is often the Microsoft Store stub (present on
// PATH but exits non-zero), and `python3` is not created by the Windows
// installer at all. Probe candidates with `--version` and keep the first
// that actually answers with exit code 0; the py launcher usually works
// on Windows machines where `python` does not.
function candidatesForPlatform(platform) {
  if (platform === "win32") {
    return [
      { command: "py", args: ["-3"] },
      { command: "python", args: [] },
      { command: "python3", args: [] },
    ];
  }
  return [
    { command: "python3", args: [] },
    { command: "python", args: [] },
  ];
}

function resolvePythonCommand({
  env = process.env,
  platform = process.platform,
  probe = spawnSync,
} = {}) {
  if (env.NEXUS_PYTHON) {
    return { command: env.NEXUS_PYTHON, args: [] };
  }
  for (const candidate of candidatesForPlatform(platform)) {
    try {
      const result = probe(candidate.command, [...candidate.args, "--version"], {
        encoding: "utf8",
        timeout: 5000,
        windowsHide: true,
      });
      if (result && result.status === 0) {
        return candidate;
      }
    } catch {
      // Keep probing the next candidate.
    }
  }
  return platform === "win32"
    ? { command: "python", args: [] }
    : { command: "python3", args: [] };
}

module.exports = { candidatesForPlatform, resolvePythonCommand };
