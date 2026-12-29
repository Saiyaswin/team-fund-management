"use strict";
for (const search of document.querySelectorAll("[data-roster-search]")) {
  const select=search.form.querySelector("[data-roster]");
  const entries=Array.from(select.options);
  search.addEventListener("input",()=>{
    const term=search.value.trim().toLocaleLowerCase();
    const matches=entries.filter(option=>option.textContent.toLocaleLowerCase().includes(term));
    select.replaceChildren(...matches);
    if(!matches.length)select.add(new Option("No matching member",""));
    search.setCustomValidity(matches.length?"":"Choose a registered member.");
  });
}
