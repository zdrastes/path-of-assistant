// Isolated content script. Never reads cookies or sends credentials to the local app.
const profile = root => root.querySelector("#statusBar .profile-link a")?.textContent.trim();
const currentLeague = () => decodeURIComponent(location.pathname.match(/^\/trade2\/search\/poe2\/([^/]+)/)?.[1] || "");
async function accountTag(name) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("poa-merchant:" + name));
  return Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
}

if (location.protocol === "https:") chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !location.pathname.startsWith("/trade2/")) return;
  if (msg.type === "identify") {
    const seller = profile(document);
    if (!seller) reply({error: "login"});
    else accountTag(seller).then(account => reply({account, league: currentLeague()}));
  } else return;
  return true;
});
