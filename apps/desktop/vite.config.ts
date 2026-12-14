import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // Loopback only: the dev API is unauthenticated (no NEXUS_API_TOKEN),
    // so the Vite proxy must never be reachable from the LAN.
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:8765", changeOrigin: false },
      "/ws": { target: "ws://127.0.0.1:8765", ws: true, changeOrigin: false },
    },
  },
  build: {
    target: "chrome130",
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (
            ["react-markdown", "remark-", "rehype-", "highlight.js", "micromark", "mdast-", "unified", "hast-"].some(
              (token) => id.includes(token)
            )
          ) {
            return "markdown";
          }
          if (id.includes("@xterm")) return "terminal";
          if (id.includes("react") || id.includes("scheduler")) return "react-vendor";
          return "vendor";
        },
      },
    },
  },
});
