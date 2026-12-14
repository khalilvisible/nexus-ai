import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

const pending = new Map();
let nextId = 1;

const reader = createInterface({ input: process.stdin, crlfDelay: Infinity });
reader.on("line", (line) => {
  let message;
  try {
    message = JSON.parse(line);
  } catch {
    return;
  }
  const entry = pending.get(message.id);
  if (!entry) return;
  pending.delete(message.id);
  if (message.ok) entry.resolve(message.result);
  else entry.reject(new Error(message.error || "Tool call failed"));
});

function call(method, params) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    process.stdout.write(JSON.stringify({ id, method, params }) + "\n");
  });
}

globalThis.nexus = {
  readFile: (path) => call("read_file", { path }),
  writeFile: (path, content) => call("write_file", { path, content }),
  listDirectory: (path = ".") => call("list_directory", { path }),
  searchFiles: (query, maxResults = 50) =>
    call("search_files", { query, max_results: maxResults }),
  runCommand: (command, timeout = 120) => call("run_command", { command, timeout }),
  log: (...args) => process.stderr.write(`${args.map(String).join(" ")}\n`),
};

function finish(error) {
  reader.close();
  const payload = error
    ? { done: true, error: String(error?.stack || error) }
    : { done: true };
  process.stdout.write(`${JSON.stringify(payload)}\n`, () => {
    process.exit(error ? 1 : 0);
  });
}

try {
  await import(pathToFileURL(process.env.NEXUS_BATCH_SCRIPT).href);
  finish(null);
} catch (error) {
  finish(error);
}
