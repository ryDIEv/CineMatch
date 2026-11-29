import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Веб-приложение CineMatch — ui/110, ui/115; сборка раздаётся nginx (ui/165).
//
// Прокси `/api` нужен только для локальной разработки: в контейнере тот же
// путь проксирует nginx.conf. Цель по умолчанию — API-слой на 8000, в том
// числе стенд `uv run python tests/interfaces/run_stub_server.py --port 8000`.
// Буферизация выключена, иначе поток SSE придёт одним куском (build.md §5, п. 3).
const apiTarget = process.env.CINEMATCH_API_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
