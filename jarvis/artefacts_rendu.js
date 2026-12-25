/* Rendus « premium » de l'encadré (chantier rendu premium, 20/12) : recette, memoire (RAM / VRAM et processus,
   arrêt d'un processus), dossiers (barres et part du total), liste (réponse structurée : étapes, points, tableau).
   Même style noir mat que la météo. Chaque rendu reçoit (item, conteneur) ; action(nom, donnees) appelle Jarvis. */
(function () {
  const R = window.RENDUS = window.RENDUS || {};
  const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const act = (nom, d) => (window.action ? window.action(nom, d) : Promise.resolve({ ok:false, erreur:"hors de Jarvis" }));
  const d8 = i => `style="animation-delay:${60 + i * 50}ms"`;
  const css = `
  .p-photo { position:relative; height:176px; border-radius:16px; overflow:hidden; margin:0 0 10px; border:1px solid var(--bord);
             background:linear-gradient(90deg,var(--verre) 0%,var(--verre2) 40%,var(--verre) 80%); background-size:300% 100%; }
  .p-photo.attente { animation:brille 1.4s linear infinite; }
  .p-photo img { width:100%; height:100%; object-fit:cover; display:block; animation:p-fondu .6s ease both; }
  @keyframes p-fondu { from { opacity:0; transform:scale(1.03); } }
  .p-photo::after { content:""; position:absolute; inset:auto 0 0 0; height:50%; pointer-events:none;
                    background:linear-gradient(180deg,transparent,rgba(5,6,10,.55)); }
  .p-photo .p-src { position:absolute; right:8px; bottom:6px; z-index:1; font-size:10px; color:rgba(255,255,255,.7); }
  .p-photo .p-msg { position:absolute; inset:0; display:grid; place-items:center; color:var(--doux); font-size:12px; z-index:1; }
  .p-chips { display:grid; grid-template-columns:repeat(3,1fr); gap:6px; margin:0 0 10px; }
  .p-chip { background:var(--verre); border:1px solid var(--bord); border-radius:12px; padding:7px 8px; text-align:center; min-width:0; }
  .p-chip b { display:block; font:600 15px/1.15 var(--titre); font-variant-numeric:tabular-nums;
              color:var(--encre); }
  .p-chip span { display:block; color:var(--doux); font-size:11.5px; margin-top:2px; }
  .p-carte { background:var(--verre); border:1px solid var(--bord); border-radius:14px; padding:10px 12px; margin-bottom:8px; }
  .p-titre { font:600 14px/1.3 var(--titre); color:var(--encre); margin:0 0 8px;
             display:flex; justify-content:space-between; }
  .p-titre span + span { color:var(--tres-doux); font-weight:400; font-size:12px; }
  .p-ingr { display:grid; grid-template-columns:1fr 1fr; gap:3px 12px; }
  .p-ingr div { display:flex; gap:7px; align-items:baseline; font-size:13px; min-width:0; cursor:pointer; }
  .p-ingr i { flex:none; width:13px; height:13px; border-radius:4px; border:1.5px solid var(--tres-doux); transform:translateY(2px); }
  .p-ingr div:hover i { border-color:var(--encre); }
  .p-ingr div.coche i { background:var(--ok); border-color:var(--ok); }
  .p-ingr div.coche span { color:var(--tres-doux); text-decoration:line-through; }
  .p-ingr small { color:var(--doux); font-size:11.5px; white-space:nowrap; }
  .p-etape { display:grid; grid-template-columns:24px 1fr; gap:9px; align-items:start; padding:5px 0; font-size:13px; line-height:1.42; }
  .p-etape + .p-etape { border-top:1px solid rgba(255,255,255,.045); }
  .p-n { width:24px; height:24px; border-radius:50%; display:grid; place-items:center; font:600 12px var(--titre); color:var(--encre);
         background:var(--verre2); }
  .p-etape.fait .p-n { background:var(--ok); color:#06140d; } .p-etape.fait > div + div { color:var(--tres-doux); } .p-recette .p-etape { cursor:pointer; }
  .p-etape > div + div { padding-top:2px; }
  .p-astuce { margin-bottom:4px; }
  @media (min-width:620px) {
    .p-recette { display:grid; grid-template-columns:minmax(210px, 2fr) 3fr; gap:0 12px; align-items:start; }
    .p-recette > .large { grid-column:1 / -1; } .p-recette .p-ingr { grid-template-columns:1fr; gap:7px; } .p-recette .p-photo { height:260px; }
    .p-recette .p-etape, .p-recette .p-ingr div { font-size:14.5px; } .p-recette .p-carte { padding:14px 16px; }
  }
  .p-astuce { font-size:12.5px; color:var(--doux); padding:8px 11px; border-radius:12px; background:var(--surface); }
  .p-astuce b { color:var(--encre); font-weight:600; }
  /* mémoire */
  .p-jauge { background:var(--verre); border:1px solid var(--bord); border-radius:14px; padding:9px 12px 10px; margin-bottom:7px; }
  .p-jauge .p-l { display:flex; align-items:baseline; gap:8px; }
  .p-jauge .p-l b { font-weight:600; font-size:13px; }
  .p-jauge .p-l span { color:var(--doux); font-size:11.5px; flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .p-jauge .p-l em { font:600 18px/1 var(--titre); font-style:normal; font-variant-numeric:tabular-nums; }
  .p-rail { height:8px; border-radius:6px; background:rgba(255,255,255,.07); overflow:hidden; margin-top:7px; }
  .p-rail i { display:block; height:100%; width:0; border-radius:6px; transition:width 1.1s cubic-bezier(.2,.8,.2,1); }
  .p-rail.chaud i { box-shadow:0 0 12px rgba(255,110,138,.55); }
  .p-mini { display:flex; gap:6px; margin:0 0 4px; flex-wrap:wrap; }
  .p-mini span { font-size:11.5px; color:var(--doux); background:var(--verre); border:1px solid var(--bord); border-radius:20px; padding:2px 9px; }
  .p-mini b { color:var(--encre); font-weight:600; }
  .p-proc { display:grid; grid-template-columns:1fr auto 26px; gap:8px; align-items:center; padding:6px 2px 6px 4px; border-radius:10px;
            transition:background .2s, opacity .4s; }
  .p-proc + .p-proc { border-top:1px solid rgba(255,255,255,.04); }
  .p-proc:hover { background:rgba(255,255,255,.035); }
  .p-proc .p-nm { min-width:0; }
  .p-proc .p-nm b { display:block; font-weight:600; font-size:13px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .p-proc .p-nm small { color:var(--tres-doux); font-size:10.5px; }
  .p-proc .p-rail { height:4px; margin-top:4px; }
  .p-proc .p-val { text-align:right; font-variant-numeric:tabular-nums; font-size:12.5px; font-weight:600; white-space:nowrap; }
  .p-proc .p-val small { display:block; color:var(--doux); font-weight:400; font-size:10.5px; }
  .p-x { all:unset; cursor:pointer; width:24px; height:24px; border-radius:8px; display:grid; place-items:center; color:var(--tres-doux);
         font-size:15px; transition:background .15s, color .15s; }
  .p-x:hover { background:rgba(255,110,138,.2); color:#fff; }
  .p-x.p-bloque { cursor:default; font-size:12px; opacity:.55; }
  .p-x.p-bloque:hover { background:none; color:var(--tres-doux); }
  .p-conf { grid-column:1 / -1; display:flex; align-items:center; gap:7px; padding:6px 8px; margin-top:4px; border-radius:10px;
            background:rgba(255,110,138,.09); border:1px solid rgba(255,110,138,.28); font-size:12.5px; }
  .p-conf span { flex:1; min-width:0; }
  .p-btn { all:unset; cursor:pointer; padding:4px 10px; border-radius:8px; font-size:12px; font-weight:600; background:var(--verre2);
           border:1px solid var(--bord); color:var(--encre); }
  .p-btn:hover { background:rgba(255,255,255,.12); }
  .p-btn.p-rouge { background:linear-gradient(90deg,#ff6e8a,#ff8c5a); border-color:transparent; color:#fff; }
  .p-btn[disabled] { opacity:.5; pointer-events:none; }
  .p-proc.p-parti { opacity:.35; }
  .p-toast { font-size:12px; color:var(--ok); min-height:15px; margin:4px 2px 0; }
  .p-toast.p-err { color:#ff8a9e; }
  .p-charge { color:var(--tres-doux); font-size:11.5px; padding:6px 4px; }
  /* dossiers */
  .p-repart { display:flex; height:10px; border-radius:6px; overflow:hidden; gap:2px; margin:2px 0 10px; background:rgba(255,255,255,.05); }
  .p-repart i { display:block; height:100%; width:0; transition:width 1.1s cubic-bezier(.2,.8,.2,1); }
  .p-dos { display:grid; grid-template-columns:30px 1fr auto; gap:10px; align-items:center; background:var(--verre); border:1px solid var(--bord);
           border-radius:12px; padding:8px 10px; margin-bottom:6px; cursor:pointer; transition:background .2s, border-color .2s, transform .2s; }
  .p-dos:hover { background:var(--verre2); border-color:rgba(139,124,255,.35); transform:translateY(-1px); }
  .p-dos .p-ic { width:30px; height:30px; border-radius:9px; display:grid; place-items:center; }
  .p-dos .p-ic svg { width:16px; height:16px; }
  .p-dos .p-nm { min-width:0; }
  .p-dos .p-nm b { display:block; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .p-dos .p-nm small { display:block; color:var(--doux); font-size:11.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; direction:rtl; text-align:left; }
  .p-dos .p-nm small bdi { direction:ltr; unicode-bidi:isolate; }
  .p-dos .p-rail { height:6px; margin-top:6px; }
  .p-dos .p-val { text-align:right; white-space:nowrap; }
  .p-dos .p-val b { display:block; font:600 14.5px/1.2 var(--titre); font-variant-numeric:tabular-nums; }
  .p-dos .p-val span { color:var(--doux); font-size:11.5px; font-variant-numeric:tabular-nums; }
  /* liste générique */
  .p-intro { font-size:13.5px; line-height:1.45; margin:0 0 9px; color:var(--encre); }
  .p-point { display:grid; grid-template-columns:10px 1fr; gap:9px; align-items:baseline; padding:5px 0; font-size:13px; line-height:1.42; }
  .p-point + .p-point { border-top:1px solid rgba(255,255,255,.045); }
  .p-point i { width:5px; height:5px; border-radius:50%; background:var(--tres-doux); transform:translateY(-2px); }
  .p-point b, .p-etape b { font-weight:600; }
  .p-table { width:100%; border-collapse:collapse; font-size:12.5px; }
  .p-table th { text-align:left; color:var(--doux); font-size:10.5px; text-transform:uppercase; letter-spacing:.06em; font-weight:600;
                padding:5px 6px; border-bottom:1px solid var(--bord); }
  .p-table td { padding:6px; border-bottom:1px solid rgba(255,255,255,.045); font-variant-numeric:tabular-nums; }
  .p-table tr:last-child td { border-bottom:0; }
  `;
  if (!document.getElementById("p-css")) {
    const st = document.createElement("style"); st.id = "p-css"; st.textContent = css; document.head.appendChild(st);
  }
  const gras = s => e(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");

  /* ------------------------------------------------------------------ recette */
  R.recette = function (item, el) {
    const d = item.donnees || {};
    const photo = !d.photo && d.photo_etat === "aucune" ? "" : d.photo        // pas de photo : pas de cadre vide
      ? `<div class="p-photo"><img src="${e(d.photo)}" alt="">${d.source_photo ? `<span class="p-src">${e(d.source_photo)}</span>` : ""}</div>`
      : `<div class="p-photo attente"><div class="p-msg">Photo en préparation…</div></div>`;
    const chip = (v, l) => `<div class="p-chip"><b>${e(v || "—")}</b><span>${e(l)}</span></div>`;
    const chips = `<div class="p-chips entree" ${d8(1)}>${chip(d.preparation, "Préparation")}${chip(d.cuisson, "Cuisson")}${chip(d.portions, "Personnes")}</div>`;
    const ingr = (d.ingredients || []).map(x => typeof x === "string" ? { nom: x } : x);
    const ingrH = ingr.length ? `<div class="p-carte entree" ${d8(2)}><div class="p-titre"><span>Ingrédients</span><span>${ingr.length}</span></div>
      <div class="p-ingr">${ingr.map(x => `<div title="Cocher"><i></i><span>${e(x.nom)}${x.quantite ? ` <small>${e(x.quantite)}</small>` : ""}</span></div>`).join("")}</div></div>` : "";
    const et = d.etapes || [];
    const etH = et.length ? `<div class="p-carte entree" ${d8(3)}><div class="p-titre"><span>Étapes</span><span>${et.length}</span></div>
      ${et.map((s, i) => `<div class="p-etape"><div class="p-n">${i + 1}</div><div>${gras(s)}</div></div>`).join("")}</div>` : "";
    const ast = d.astuce ? `<div class="p-astuce entree" ${d8(4)}><b>Astuce</b> · ${e(d.astuce)}</div>` : "";
    el.innerHTML = `<div class="p-recette">${photo ? `<div class="entree large">${photo}</div>` : ""}<div class="large">${chips}</div>${ingrH}${etH}<div class="large">${ast}</div></div>`;
    const vus = new Set(d.coches || []);                                      // ce qu'il a coché reste coché
    const cocher = (sel, cl, p) => el.querySelectorAll(sel).forEach((x, i) => {
      x.classList.toggle(cl, vus.has(p + i));
      x.onclick = () => { const oui = x.classList.toggle(cl); vus[oui ? "add" : "delete"](p + i); d.coches = [...vus]; act("cocher", { ident:item.ident, cle:p + i, oui }); };
    });
    cocher(".p-ingr div", "coche", "i"); cocher(".p-etape", "fait", "e");
    const img = el.querySelector(".p-photo img");
    if (img) img.addEventListener("load", () => window.dispatchEvent(new Event("resize")));
  };

  /* ------------------------------------------------------------------ mémoire (RAM / VRAM, processus) */
  const DEG = { ram: "linear-gradient(90deg,#8b7cff,#ff6e8a)", vram: "linear-gradient(90deg,#4cc9f0,#8b7cff)" };
  R.memoire = function (item, el) {
    const d = item.donnees || {}, r = d.ram || {}, g = d.gpu;
    const jauge = (titre, sous, pct, deg) => `<div class="p-jauge entree"><div class="p-l"><b>${e(titre)}</b><span>${e(sous)}</span>
        <em>${pct == null ? "—" : Math.round(pct) + " %"}</em></div>
      <div class="p-rail${pct >= 90 ? " chaud" : ""}"><i data-l="${Math.max(1, Math.min(100, pct || 0))}" style="background:${deg}"></i></div></div>`;
    let h = jauge("Mémoire vive", `${r.utilise_txt || "?"} sur ${r.total_txt || "?"}`, r.pct, DEG.ram);
    h += g ? jauge("Carte graphique", `${g.utilise_txt} sur ${g.total_txt}${g.temperature != null ? " · " + g.temperature + " °C" : ""}`, g.pct, DEG.vram)
           : `<div class="p-jauge entree"><div class="p-l"><b>Carte graphique</b><span>pas de carte NVIDIA lue</span><em>—</em></div></div>`;
    const mini = [d.cpu != null ? `Processeur <b>${Math.round(d.cpu)} %</b>` : "", d.disque ? `Disque C <b>${e(d.disque.libre_txt)}</b> libres` : "",
                  d.modele ? `Modèle <b>${e(d.modele)}</b>` : "", `ComfyUI <b>${d.comfy ? "ouvert" : "fermé"}</b>`, d.mode ? `Cerveau <b>${e(d.mode)}</b>` : ""].filter(Boolean);
    h += `<div class="p-mini entree" ${d8(1)}>${mini.map(m => `<span>${m}</span>`).join("")}</div>`;
    const liste = (titre, rows, deg, quoi) => {
      if (!rows) return "";
      const max = Math.max(1, ...rows.map(p => p.taille || 0));
      const corps = rows.length ? rows.map((p, i) => `<div class="p-proc" data-cle="${e(p.cle)}" data-nom="${e(p.nom)}" data-nb="${p.nb || 1}">
          <div class="p-nm"><b title="${e(p.detail || p.nom)}">${e(p.nom)}</b><small>${p.nb > 1 ? p.nb + " processus" : "1 processus"}${p.protege ? " · protégé" : ""}</small>
            <div class="p-rail"><i data-l="${Math.max(3, Math.round(100 * (p.taille || 0) / max))}" style="background:${deg}"></i></div></div>
          <div class="p-val">${e(p.txt)}<small>${p.pct != null ? Math.round(p.pct) + " %" : ""}</small></div>
          ${p.protege ? `<button class="p-x p-bloque" title="${e(p.raison || "Protégé")}">🔒</button>` : `<button class="p-x" title="Arrêter ${e(p.nom)}">✕</button>`}</div>`).join("")
        : `<div class="p-charge">${quoi === "vram" ? "Rien de notable sur la carte." : "Mesure en cours…"}</div>`;
      return `<div class="p-carte entree" ${d8(2)}><div class="p-titre"><span>${e(titre)}</span><span>${rows.length ? "triés" : ""}</span></div>${corps}</div>`;
    };
    h += liste("Mémoire vive · qui consomme", d.procs_ram || (d.complet ? [] : null) || [], DEG.ram, "ram");
    h += liste("Carte graphique · qui consomme", d.procs_vram || [], DEG.vram, "vram");
    if (!d.complet) h += `<div class="p-charge">Détail de la mémoire vive dans une seconde…</div>`;
    h += `<div class="p-toast" id="p-toast"></div>`;
    el.innerHTML = h;
    const toast = (t, err) => { const x = el.querySelector("#p-toast"); if (x) { x.textContent = t; x.classList.toggle("p-err", !!err); } };
    el.querySelectorAll(".p-proc").forEach(row => {
      const x = row.querySelector(".p-x:not(.p-bloque)");
      if (!x) return;
      x.onclick = () => {
        el.querySelectorAll(".p-conf").forEach(c => c.remove());
        const nb = +row.dataset.nb;
        const c = document.createElement("div");
        c.className = "p-conf";
        c.innerHTML = `<span>Arrêter <b>${e(row.dataset.nom)}</b>${nb > 1 ? ` (${nb} processus)` : ""} ? Le travail non enregistré sera perdu.</span>
          <button class="p-btn" data-b="non">Annuler</button><button class="p-btn p-rouge" data-b="oui">Arrêter</button>`;
        row.appendChild(c);
        window.dispatchEvent(new Event("resize"));
        c.querySelector('[data-b="non"]').onclick = () => { c.remove(); window.dispatchEvent(new Event("resize")); };
        c.querySelector('[data-b="oui"]').onclick = async ev => {
          ev.target.disabled = true; ev.target.textContent = "…";
          const res = await act("machine_arreter", { cle: row.dataset.cle, nom: row.dataset.nom });
          const out = res && res.ok ? res.resultat || {} : { ok: false, message: (res && res.erreur) || "échec" };
          c.remove();
          if (out.ok) { row.classList.add("p-parti"); toast(out.message || "Arrêté."); }
          else toast(out.message || "Impossible d'arrêter ce processus.", true);
        };
      };
    });
  };

  /* ------------------------------------------------------------------ dossiers (barres, part du total) */
  const TEINTES = ["#8b7cff", "#ff6e8a", "#4cc9f0", "#3ddc97", "#f5b14c", "#ff9f5a", "#7aa2ff", "#c084fc", "#2dd4bf", "#f472b6"];
  const ICO_DOS = '<path d="M3 5h6l2 2h10v12H3V5Z"/>';
  R.dossiers = function (item, el) {
    const d = item.donnees || {}, it = d.items || [];
    const hero = `<div class="hero entree">
      <div class="tuile"><b>${e(d.total_txt)}</b><span>${it.length} dossiers · ${e(d.part_occupe_txt || "—")} de l'occupé</span><div class="jauge"><i data-l="${Math.min(100, d.part_occupe || 0)}"></i></div></div>
      <div class="tuile"><b>${e(d.libre_txt || "—")}</b><span>libres · disque plein à ${Math.round(d.occupe_pct || 0)} %</span><div class="jauge"><i data-l="${Math.min(100, d.occupe_pct || 0)}"></i></div></div></div>`;
    const rep = `<div class="p-repart entree" ${d8(1)} title="Répartition">${it.map((x, i) => `<i data-l="${x.part || 0}" style="background:${TEINTES[i % TEINTES.length]}" title="${e(x.nom)} · ${e(x.part_txt)}"></i>`).join("")}</div>`;
    const rows = it.map((x, i) => { const c = TEINTES[i % TEINTES.length];
      return `<div class="p-dos entree" ${d8(i + 2)} data-chemin="${e(x.chemin)}" title="Montrer dans l'Explorateur">
        <div class="p-ic" style="background:${c}22;color:${c}"><svg viewBox="0 0 24 24" fill="currentColor">${ICO_DOS}</svg></div>
        <div class="p-nm"><b>${e(x.nom)}</b><small><bdi>${e(x.chemin)}</bdi></small>
          <div class="p-rail"><i data-l="${Math.max(2, Math.min(100, x.part || 0))}" style="background:linear-gradient(90deg,${c},${c}aa)"></i></div></div>
        <div class="p-val"><b>${e(x.taille_txt)}</b><span>${e(x.part_txt)} du total</span></div></div>`; }).join("");
    el.innerHTML = hero + rep + rows + (d.note ? `<div class="note">${e(d.note)}</div>` : "");
  };

  /* ------------------------------------------------------------------ liste (réponse structurée) */
  R.liste = function (item, el) {
    const d = item.donnees || {};
    let h = d.intro ? `<div class="p-intro entree">${gras(d.intro)}</div>` : "";
    if (d.style === "tableau" && (d.lignes || []).length) {
      h += `<div class="p-carte entree" ${d8(1)}><table class="p-table"><thead><tr>${(d.colonnes || []).map(c => `<th>${e(c)}</th>`).join("")}</tr></thead>
        <tbody>${d.lignes.map(l => `<tr>${l.map(c => `<td>${gras(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
    } else {
      const it = d.items || [];
      h += `<div class="p-carte entree" ${d8(1)}>${d.titre_section ? `<div class="p-titre"><span>${e(d.titre_section)}</span><span>${it.length}</span></div>` : ""}
        ${it.map((s, i) => d.style === "etapes" ? `<div class="p-etape"><div class="p-n">${i + 1}</div><div>${gras(s)}</div></div>`
                                               : `<div class="p-point"><i></i><div>${gras(s)}</div></div>`).join("")}</div>`;
    }
    if (d.conclusion) h += `<div class="note entree" ${d8(2)}>${gras(d.conclusion)}</div>`;
    el.innerHTML = h;
  };
})();
