// Butterbot's Activity page (decision 0019): sign in through Discord, then
// show your money and who else has the Activity open. Every value is set
// with textContent, never as HTML.
import { DiscordSDK } from "./discord-sdk.js";

const statusLine = document.getElementById("status");
const inDiscord = new URLSearchParams(location.search).has("frame_id");
// Inside Discord the page's own requests go through its proxy's /.proxy path.
const api = (path) => `${inDiscord ? "/.proxy" : ""}/api/${path}`;
const money = (n) => `$${Number(n).toLocaleString("en-US")}`;

function say(text, error = false) {
  statusLine.textContent = text;
  statusLine.classList.toggle("error", error);
}

class Busy extends Error {}

async function json(path, options = {}) {
  const response = await fetch(api(path), options);
  if (response.status === 429) throw new Busy(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

function showMe(me) {
  document.getElementById("me-name").textContent = me.name;
  document.getElementById("wallet").textContent = money(me.wallet);
  document.getElementById("bank").textContent = `${money(me.bank)} / ${money(me.bank_cap)}`;
  const days = me.streak === 1 ? "day" : "days";
  document.getElementById("streak").textContent = `${me.streak} ${days}`;
  document.getElementById("me").hidden = false;
}

function showPeople(participants, myId) {
  const list = document.getElementById("people");
  list.replaceChildren(
    ...participants.map((p) => {
      const item = document.createElement("li");
      item.textContent = p.nickname || p.global_name || p.username;
      if (p.id === myId) item.classList.add("you");
      return item;
    }),
  );
  document.getElementById("here").hidden = false;
}

async function start() {
  if (!inDiscord) {
    say("Open this from Discord: press the Apps button in a channel and pick Butterbot.", true);
    return;
  }
  const { client_id } = await json("config");
  const sdk = new DiscordSDK(client_id);
  await sdk.ready();
  const { code } = await sdk.commands.authorize({
    client_id,
    response_type: "code",
    state: "",
    prompt: "none",
    scope: ["identify"],
  });
  const { access_token } = await json("token", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });
  const auth = await sdk.commands.authenticate({ access_token });
  const me = await json("me", { headers: { Authorization: `Bearer ${access_token}` } });
  showMe(me);
  const { participants } = await sdk.commands.getInstanceConnectedParticipants();
  showPeople(participants, auth.user.id);
  sdk.subscribe("ACTIVITY_INSTANCE_PARTICIPANTS_UPDATE", (update) =>
    showPeople(update.participants, auth.user.id),
  );
  say("Signed in");
}

start().catch((error) => {
  console.error(error);
  if (error instanceof Busy) {
    say("Lots of people are opening this right now. Try again in a minute.", true);
  } else {
    say("Couldn't connect. Close the Activity and open it again.", true);
  }
});
