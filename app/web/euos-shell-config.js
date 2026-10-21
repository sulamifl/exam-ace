/*
 * Конфигурация EduOS-шелла для продукта «exam-ace».
 *
 * Грузится ДО euos-shell.js. Здесь assetBase пустой, потому что app/server.py
 * отдаёт файлы шелла корневыми роутами (/euos-shell.js, /euos-shell.css,
 * /euos-shell-config.js) — маунта статики в приложении нет.
 *
 * Домены ниже — шаблон. Замените на реальные адреса деплоя.
 */
window.EUOS_SHELL_CONFIG = {
  current: "exam-ace",
  currentLabel: "exam-ace",

  assetBase: "",
  homeUrl: "https://eduos.example.org",
  consolePath: "https://eduos.example.org/docs",

  products: [
    { id: "eduos", label: "EduOS", icon: "🧭", url: "https://eduos.example.org" },
    { id: "saiyan", label: "Saiyan", icon: "🐉", url: "https://saiyan.example.org/console/" },
    { id: "exam-ace", label: "exam-ace", icon: "📝", url: "https://exam-ace.example.org" },
    { id: "leadai", label: "LeadAI", icon: "🎯", url: "https://leadai.example.org/federation" }
  ]
};
