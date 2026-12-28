const statuses = {
  page:"Загружены видимые сделки. Срок и моды без полной истории недоступны. Фоновая проверка продолжится по расписанию.",
  league:"Выберите подключённую лигу в истории торговца.",
  receipts:"Не найдены сделки с точным временем и известной валютой. Обновите англоязычную страницу истории.",
  ok:"Фоновая синхронизация работает.", partial:"Фоновая проверка получила часть данных. Для некоторых вещей срок может быть неизвестен.",
  account:"Проверьте аккаунт на сайте PoE. Для другого аккаунта сначала очистите журнал торговца.",
  key:"Код отозван или неверен. Подключитесь заново.", offline:"Запустите Path of Assistant. При смене порта получите новый код.",
  tab:"Откройте историю на pathofexile2.com/trade/history или поиск на www.pathofexile.com и обновите страницу.",
  profile:"Не удалось подтвердить профиль на новом сайте. Проверьте вход и откройте историю торговли.",
  login:"Откройте торговлю PoE 2 и проверьте вход в аккаунт. Фоновая проверка повторится автоматически.", format:"Сайт вернул незнакомый формат данных.",
  limit:"Пауза по ограничению сайта.", website:"Не удалось выполнить фоновую проверку. Проверьте доступность сайта и вход в аккаунт.",
  waiting:"Подключено. Ожидаю следующей проверки.", busy:"Проверка уже идёт."
};
const $ = id => document.getElementById(id);
async function render(status) {
  const data = await chrome.storage.local.get(["link","status","lastHistory","added","blocked","background","checked",
    "autoPage","lastTab","retryFeed"]);
  $("pair").hidden = !!data.link;
  $("stop").hidden = !data.link;
  $("modern").hidden = !data.link;
  $("page").hidden = !data.link;
  $("auto").hidden = $("explain").hidden = !data.link;
  $("auto").textContent = data.autoPage ? "Отключить временную вкладку" : "Включить временную вкладку каждые 20 минут";
  $("auto").dataset.action = data.autoPage ? "disable" : "enable";
  const current = !data.background && data.link && ["tab","ok","partial"].includes(data.status) ? "waiting" : data.status;
  const usingTab = data.autoPage && data.retryFeed > Date.now();
  $("info").textContent = [data.link?.league, data.link && (usingTab ? "pathofexile2.com · временная вкладка" : new URL(data.link.path).hostname), statuses[status || current],
    data.lastTab && ("Автозагрузка страницы в " + new Date(data.lastTab).toLocaleString("ru")),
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
for (const type of ["modern","page"]) $(type).onclick = async () => {
  $("info").textContent = "Проверяю профиль и продажи…";
  const result = await chrome.runtime.sendMessage({type});
  await render(result?.status);
};
$("stop").onclick = async () => { await chrome.runtime.sendMessage({type:"stop"}); await render(); };
$("auto").onclick = async () => {
  $("auto").disabled = true;
  $("info").textContent = "Обновляю режим синхронизации…";
  try {
    const result = await chrome.runtime.sendMessage({type:$("auto").dataset.action});
    await render(result?.status);
  } finally { $("auto").disabled = false; }
};
render();
