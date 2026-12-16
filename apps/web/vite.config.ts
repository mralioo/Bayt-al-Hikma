import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: { port: 8021, proxy: { "/api": "http://localhost:8020", "/sources": "http://localhost:8020" } },
  build: { chunkSizeWarningLimit: 1500 },
});
