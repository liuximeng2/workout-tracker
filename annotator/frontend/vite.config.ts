import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Ports differ from the fpov-workout annotator (5173 / 8000) so both can run at once.
const API = process.env.WT_API_URL ?? "http://127.0.0.1:8010";

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.WT_UI_PORT ?? 5180),
    strictPort: true,
    proxy: { "/api": API, "/media": API },
  },
});
