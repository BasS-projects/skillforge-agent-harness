const groupsEl = document.querySelector("#service-groups");

function resolveUrl(template) {
  const current = new URL(window.location.href);
  return template
    .replaceAll("{protocol}", current.protocol.replace(":", ""))
    .replaceAll("{host}", current.hostname);
}

function groupServices(services) {
  return services.reduce((groups, service) => {
    const group = service.group || "Other";
    groups[group] ||= [];
    groups[group].push(service);
    return groups;
  }, {});
}

function render(services) {
  const groups = groupServices(services);
  groupsEl.innerHTML = "";

  for (const [groupName, items] of Object.entries(groups)) {
    const section = document.createElement("section");
    section.className = "group";

    const heading = document.createElement("h2");
    heading.textContent = groupName;
    section.append(heading);

    const cards = document.createElement("div");
    cards.className = "cards";

    for (const item of items) {
      const url = resolveUrl(item.url);
      const card = document.createElement("article");
      card.className = "card";
      card.innerHTML = `
        <div>
          <h3></h3>
          <p></p>
        </div>
        <div class="card-footer">
          <span class="url"></span>
          <a class="button" target="_blank" rel="noreferrer">Open</a>
        </div>
      `;
      card.querySelector("h3").textContent = item.name;
      card.querySelector("p").textContent = item.description;
      card.querySelector(".url").textContent = url;
      card.querySelector(".button").href = url;
      card.querySelector(".button").setAttribute("aria-label", `Open ${item.name}`);
      cards.append(card);
    }

    section.append(cards);
    groupsEl.append(section);
  }
}

async function loadServices() {
  try {
    const response = await fetch("./services.json", { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`Failed to load services.json: ${response.status}`);
    }
    render(await response.json());
  } catch (error) {
    groupsEl.innerHTML = `<p class="error">${error.message}</p>`;
  }
}

loadServices();
