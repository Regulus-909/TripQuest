import { createApp } from "vue";
import { createPinia } from "pinia";
import { createRouter, createWebHashHistory } from "vue-router";
import App from "./App.vue";
import "./style.css";
const router = createRouter({
  history: createWebHashHistory(),
  scrollBehavior: (to, from) =>
    to.path !== from.path ? { top: 0 } : undefined,
  routes: [{ path: "/:page?", component: App }],
});
createApp(App).use(createPinia()).use(router).mount("#app");
