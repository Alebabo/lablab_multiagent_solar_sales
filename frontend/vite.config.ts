import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backendTarget = process.env.BACKEND_PROXY_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/agent1.1": backendTarget,
      "/agent2": backendTarget,
      "/agents": backendTarget,
      "/api": backendTarget,
      "/call-agent": backendTarget,
      "/dashboard": backendTarget,
      "/finder": backendTarget,
      "/health": backendTarget,
      "/manager": backendTarget,
      "/orchestrator": backendTarget,
      "/places": backendTarget,
      "/twilio": backendTarget
    }
  }
});
