import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";
export default defineConfig(({mode})=>{
const rootEnv=loadEnv(mode,decodeURIComponent(new URL('..',import.meta.url).pathname),'VITE_');
const frontendEnv=loadEnv(mode,decodeURIComponent(new URL('.',import.meta.url).pathname),'VITE_');
return {
  plugins: [vue()],
  define:{'import.meta.env.VITE_BAIDU_BROWSER_AK':JSON.stringify(frontendEnv.VITE_BAIDU_BROWSER_AK||rootEnv.VITE_BAIDU_BROWSER_AK||'')},
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
};});
