import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/agent1.1": "http://127.0.0.1:8000",
      "/agent2": "http://127.0.0.1:8000",
      "/agents": "http://127.0.0.1:8000",
      "/call-agent": "http://127.0.0.1:8000",
      "/dashboard": "http://127.0.0.1:8000",
      "/finder": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
      "/manager": "http://127.0.0.1:8000",
      "/orchestrator": "http://127.0.0.1:8000",
      "/places": "http://127.0.0.1:8000",
      "/twilio": "http://127.0.0.1:8000"
    }
  }
});
