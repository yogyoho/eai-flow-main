/**
 * MatEval standalone frontend Vite config (EAI-CUSTOM).
 *
 * 子路径部署：主系统 nginx :2026 将 /mateval/* 透传到本容器 :3040（前缀不改写），
 * 产物资产引用必须带 /mateval/ 前缀（base 定死，dev 下同样生效：
 * 本地开发地址为 http://localhost:3040/mateval/）。
 *
 * dev proxy 对齐生产 nginx 语义：/api/* 原样转发到主系统 nginx :2026
 * （/api/mateval/* 由 nginx 改写为 MatEval 后端 /api/v1/*；
 *   /api/permissions/* 走主系统会话，localhost 跨端口共享 cookie jar，
 *   credentials:"include" 即可带上会话）。
 */
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import path from "node:path";
import { defineConfig } from "vite";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "/mateval/",
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  server: {
    port: 3040,
    proxy: {
      "/api": {
        target: "http://localhost:2026",
        changeOrigin: true,
      },
    },
  },
});
