import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // Loopback only: the dev API is unauthenticated (no NEXUS_API_TOKEN),
    // so the Vite proxy must never be reachable from the LAN.
    host: "127.0.0.1",
    port: Number(process.env.VITE_PORT ?? 5173),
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
        // NOTE: do not split react/markdown into separate manual chunks.
        // Rollup produced a circular chunk graph (entry <-> markdown <->
        // react-vendor) whose production bundle crashed at startup with
        // "Cannot access 'Jr' before initialization" (black window in the
        // packaged app; Vite dev mode does not reproduce it). A single
        // vendor chunk plus the standalone terminal chunk is cycle-free;
        // route-level lazy() splitting is unaffected.
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (id.includes("@xterm")) return "terminal";
          return "vendor";
        },
      },
    },
  },
});
