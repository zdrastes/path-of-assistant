const statuses = {
  page:"История проверена через вкладку. Следующая проверка пройдёт автоматически.",
  unconfirmed:"Сервер не подтвердил запись вовремя. Данные могли сохраниться. Следующая проверка пройдёт автоматически.",
  rows:"Не удалось подтвердить владельца или прочитать параметры объявлений.",
  league:"Выберите подключённую лигу в истории торговца.",
  receipts:"Не найдены сделки с точным временем и известной валютой. Обновите англоязычную страницу истории.",
  ok:"Фоновая синхронизация работает.", partial:"Фоновая проверка получила часть данных. Для некоторых вещей срок может быть неизвестен.",
  account:"Проверьте аккаунт на сайте PoE. Для другого аккаунта сначала очистите журнал торговца.",
  key:"Код отозван или неверен. Подключитесь заново.", offline:"Запустите Path of Assistant. При смене порта получите новый код.",
  tab:"Откройте историю на pathofexile2.com/trade/history или поиск на www.pathofexile.com и обновите страницу.",
  profile:"Не удалось подтвердить профиль на новом сайте. Проверьте вход и откройте историю торговли.",
  local_error:"Локальный сервер отклонил снимок. Проверьте обновление Path of Assistant.",
  login:"Откройте торговлю PoE 2 и проверьте вход в аккаунт. Фоновая проверка повторится автоматически.", format:"Сайт вернул незнакомый формат данных.",
  limit:"Пауза по ограничению сайта.", website:"Не удалось выполнить фоновую проверку. Проверьте доступность сайта и вход в аккаунт.",
  waiting:"Подключено. Ожидаю следующей проверки.", busy:"Проверка уже идёт."
};
const $ = id => document.getElementById(id);
async function render(status) {
  const data = await chrome.storage.local.get(["link","status","lastHistory","added","blocked","background","checked",
    "verifiedPackage","reloaded","historyCount","detailCount","autoPage","lastTab","retryFeed","lastListings","listingCount","listingTotal",
    "listingError","historyError","historyPartial","listingsPartial","retryAt","tabIssue","pageAt"]);
  $("pair").hidden = !!data.link;
  $("stop").hidden = !data.link;
  $("modern").hidden = !data.link;
  $("page").hidden = !data.link;
  $("auto").hidden = $("explain").hidden = !data.link;
  $("auto").textContent = data.autoPage ? "Отключить временную вкладку" : "Включить временную вкладку каждые 20 минут";
  $("auto").dataset.action = data.autoPage ? "disable" : "enable";
  const usingTab = data.autoPage && data.retryFeed > Date.now();
  const stamp = time => new Date(time).toLocaleString("ru");
  const paused = data.blocked > Date.now();
  const current = status || data.status;
  $("info").textContent = [data.link?.league, data.link && (usingTab ? "pathofexile2.com · временная вкладка" : new URL(data.link.path).hostname),
    current==="tab" && ["window","create"].includes(data.tabIssue) ? "" :
      current === "limit" && !paused ? "Пауза закончилась. Ожидаю следующей проверки." : statuses[current],
    current==="waiting" && data.tabIssue==="session" && "Фоновый запрос не подтвердил вход. Проверю через временную вкладку после паузы.",
    current==="tab" && data.autoPage && ({
      window:"Откройте обычное окно Chrome. Можно свернуть его. Вкладка торговли откроется автоматически.",
      create:"Chrome не создал временную вкладку. Откройте обычное окно Chrome для повторной проверки.",
      loading:"Страница не загрузилась за 30 секунд.",
      receiver:"Страница открылась, но расширение не получило ответ. Проверьте доступ расширения к сайту.",
      interrupted:"Вкладка была закрыта или выбрана вручную.",
      redirect:"Открылась другая страница. Проверьте вход в аккаунт.",
      discarded:"Браузер выгрузил вкладку для экономии памяти."
    })[data.tabIssue],
    usingTab && data.pageAt>Date.now() && ("Автопроверка не раньше " + stamp(Math.max(data.pageAt, data.retryAt||0, data.blocked||0))),
    "Расширение v"+chrome.runtime.getManifest().version+(data.reloaded?" · автообновление "+stamp(data.reloaded):""),
    data.link && data.verifiedPackage===chrome.runtime.getManifest().version && "Сервер подтвердил версию расширения после обновления.",
    data.lastTab && ("Последняя автозагрузка · " + stamp(data.lastTab)),
    data.link && ("Продажи · " + (data.lastHistory ? stamp(data.lastHistory) + " · новых " + data.added +
      (data.historyPartial ? " · частично" : "") : "ещё не загружены")),
    data.link && data.lastHistory && Number.isInteger(data.detailCount) &&
      (data.detailCount ? "С данными предмета за последнюю проверку · " + data.detailCount : "Получены только строки истории без характеристик."),
    data.link && data.lastHistory && data.historyCount>data.detailCount &&
      ("Без свойств · "+(data.historyCount-data.detailCount)+". Для таких продаж проверьте привязку в истории крафта."),
    data.link && data.historyPartial && "Часть продаж ещё не сверена. Проверьте расходы и резерв в разделе «Сундук → Капитал».",
    data.historyError && ("Продажи · " + statuses[data.historyError]),
    data.link && ("Объявления · " + (data.lastListings ? stamp(data.lastListings) + " · получено " + data.listingCount +
      (data.listingTotal > data.listingCount ? " из " + data.listingTotal : "") +
      (data.listingsPartial ? " · частично" : "") : "ещё не загружены")),
    data.listingError && ("Объявления · " + statuses[data.listingError]),
    paused && ("Пауза сайта до " + stamp(data.blocked)),
    data.link && data.retryAt > Date.now() && data.retryAt > (data.blocked || 0) &&
      ("Повторная попытка не раньше " + stamp(data.retryAt))].filter(Boolean).join("\n");
}
$("pair").onsubmit = async e => {
  e.preventDefault();
  $("info").textContent = "Проверяю подключение…";
  const result = await chrome.runtime.sendMessage({type:"start", key:$("key").value.trim()});
  $("key").value = "";
  await render(result?.status);
};
for (const type of ["modern","page"]) $(type).onclick = async () => {
  $("info").textContent = "Проверяю продажи и объявления…";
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
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && (changes.status || changes.checked || changes.blocked)) render();
});
render();
