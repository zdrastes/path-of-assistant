const statuses = {
  ok:"Фоновая синхронизация работает.", partial:"Фоновая проверка получила часть данных. Для некоторых вещей срок может быть неизвестен.",
  account:"Проверьте аккаунт на сайте PoE. Для другого аккаунта сначала очистите журнал торговца.",
  key:"Код отозван или неверен. Подключитесь заново.", offline:"Запустите Path of Assistant. При смене порта получите новый код.",
  tab:"Откройте страницу поиска лиги на www.pathofexile.com или ru.pathofexile.com и обновите её.",
  login:"Откройте торговлю PoE 2 и проверьте вход в аккаунт. Фоновая проверка повторится автоматически.", format:"Сайт вернул незнакомый формат данных.",
  limit:"Пауза по ограничению сайта.", website:"Не удалось выполнить фоновую проверку. Проверьте доступность сайта и вход в аккаунт.",
  waiting:"Подключено. Ожидаю следующей проверки.", busy:"Проверка уже идёт."
};
const $ = id => document.getElementById(id);
async function render(status) {
  const data = await chrome.storage.local.get(["link","status","lastHistory","added","blocked","background","checked"]);
  $("pair").hidden = !!data.link;
  $("stop").hidden = !data.link;
  const current = !data.background && data.link && ["tab","ok","partial"].includes(data.status) ? "waiting" : data.status;
  $("info").textContent = [data.link?.league, statuses[status || current],
    data.link && data.background && data.checked && ("Фоновая проверка в " + new Date(data.checked).toLocaleString("ru")),
    data.link && data.lastHistory && ("История в " + new Date(data.lastHistory).toLocaleString("ru") + " · новых сделок " + data.added),
    data.blocked > Date.now() && ("Пауза до " + new Date(data.blocked).toLocaleTimeString("ru"))].filter(Boolean).join(" · ");
}
$("pair").onsubmit = async e => {
  e.preventDefault();
  $("info").textContent = "Проверяю подключение…";
  const result = await chrome.runtime.sendMessage({type:"start", key:$("key").value.trim()});
  $("key").value = "";
  await render(result?.status);
};
$("stop").onclick = async () => { await chrome.runtime.sendMessage({type:"stop"}); await render(); };
render();
