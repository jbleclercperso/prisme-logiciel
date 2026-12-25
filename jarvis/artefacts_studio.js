/* Panneau « Nouvelle création » du Studio (jarvis/studio_panneau.py) : zones glisser-déposer pour la photo et/ou la
   vidéo, durée, qualité, format, « voir la photo avant la vidéo », « améliorer la photo d'abord », puis le suivi des
   étapes, l'accord (▶ Lancer) et le résultat. L'état vit côté Jarvis : la page relit `studio_p_etat` toutes les 1,5 s
   et envoie chaque changement (`studio_p_maj`), donc « vas-y » à la voix lance exactement ce qui est affiché. */
(function () {
  const R = window.RENDUS = window.RENDUS || {};
  const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const act = (nom, d) => (window.action ? window.action(nom, d) : Promise.resolve({ ok:false, erreur:"hors de Jarvis" }));
  const css = `
  .sp { display:flex; flex-direction:column; gap:9px; }
  .sp-mode { margin-bottom:9px; }
  .sp-seg { display:flex; gap:5px; flex-wrap:wrap; }
  .sp-seg button { all:unset; cursor:pointer; padding:5px 10px; border-radius:10px; font-size:12.5px; font-weight:600; color:var(--doux);
                   background:var(--verre); border:1px solid var(--bord); transition:background .15s, color .15s, border-color .15s; }
  .sp-seg button:hover { color:var(--encre); background:var(--verre2); }
  .sp-seg button.on { color:#fff; background:linear-gradient(135deg,rgba(139,124,255,.45),rgba(255,110,138,.32)); border-color:rgba(139,124,255,.6); }
  .sp-l { font-size:10.5px; color:var(--doux); text-transform:uppercase; letter-spacing:.08em; font-weight:600; margin:0 0 4px 2px; }
  .sp textarea { width:100%; box-sizing:border-box; min-height:52px; resize:vertical; background:var(--verre); color:var(--encre);
                 border:1px solid var(--bord); border-radius:12px; padding:8px 10px; font:13px/1.4 "Segoe UI",sans-serif; outline:none; }
  .sp textarea:focus { border-color:rgba(139,124,255,.6); }
  .sp-zones { display:grid; grid-template-columns:1fr 1fr; gap:7px; }
  .sp-zones.un { grid-template-columns:1fr; }
  .sp-zone { position:relative; min-height:86px; border-radius:14px; border:1.5px dashed rgba(255,255,255,.18); background:var(--verre);
             display:flex; align-items:center; gap:9px; padding:8px 10px; cursor:pointer; transition:border-color .15s, background .15s; overflow:hidden; }
  .sp-zone:hover, .sp-zone.survol { border-color:rgba(139,124,255,.75); background:rgba(139,124,255,.09); }
  .sp-zone.plein { border-style:solid; border-color:rgba(61,220,151,.45); }
  .sp-zone.requis:not(.plein) { border-color:rgba(255,209,102,.5); }
  .sp-zone .sp-ic { flex:none; width:58px; height:58px; border-radius:11px; display:grid; place-items:center; font-size:22px;
                    background:rgba(255,255,255,.05); overflow:hidden; position:relative; }
  .sp-zone .sp-ic img, .sp-zone .sp-ic video { width:100%; height:100%; object-fit:cover; display:block; }
  .sp-zone .sp-ic .sp-jouer { position:absolute; inset:auto 3px 3px auto; font-size:10px; background:rgba(0,0,0,.6); border-radius:5px; padding:1px 4px; }
  .sp-zone .sp-tx { min-width:0; flex:1; }
  .sp-zone .sp-tx b { display:block; font-size:12.5px; font-weight:600; }
  .sp-zone .sp-tx small { display:block; color:var(--doux); font-size:11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .sp-zone .sp-x { all:unset; position:absolute; top:4px; right:5px; width:20px; height:20px; border-radius:6px; display:grid; place-items:center;
                   color:var(--tres-doux); font-size:13px; }
  .sp-zone .sp-x:hover { background:rgba(255,110,138,.25); color:#fff; }
  .sp-ligne { display:flex; align-items:center; justify-content:space-between; gap:8px; flex-wrap:wrap; }
  .sp-coche { display:flex; align-items:center; gap:8px; font-size:12.5px; cursor:pointer; padding:3px 2px; user-select:none; }
  .sp-coche i { flex:none; width:30px; height:17px; border-radius:10px; background:rgba(255,255,255,.12); position:relative; transition:background .2s; }
  .sp-coche i::after { content:""; position:absolute; top:2px; left:2px; width:13px; height:13px; border-radius:50%; background:#fff; transition:left .2s; }
  .sp-coche.on i { background:linear-gradient(90deg,var(--a1),var(--a2)); }
  .sp-coche.on i::after { left:15px; }
  .sp-coche.off { opacity:.45; cursor:default; }
  .sp-coche small { color:var(--tres-doux); font-size:11px; }
  .sp-note { font-size:11.5px; color:var(--doux); padding:0 2px; }
  .sp-msg { font-size:12.5px; color:#ffb4c0; background:rgba(255,110,138,.09); border:1px solid rgba(255,110,138,.25); border-radius:10px; padding:6px 9px; }
  .sp-manque { font-size:12px; color:#ffd166; padding:0 2px; }
  .sp-go { all:unset; cursor:pointer; text-align:center; padding:10px 14px; border-radius:13px; font-weight:700; font-size:14px; color:#fff;
           background:linear-gradient(90deg,var(--a1),var(--a2)); box-shadow:0 6px 22px rgba(139,124,255,.28); flex:1; }
  .sp-go[disabled] { opacity:.45; pointer-events:none; box-shadow:none; }
  .sp-go.attente { background:linear-gradient(90deg,#3ddc97,#4cc9f0); box-shadow:0 6px 22px rgba(61,220,151,.28); }
  .sp-sec { all:unset; cursor:pointer; padding:9px 12px; border-radius:12px; font-size:12.5px; font-weight:600; color:var(--doux);
            background:var(--verre); border:1px solid var(--bord); }
  .sp-sec:hover { color:var(--encre); background:var(--verre2); }
  .sp-plan { background:var(--verre); border:1px solid var(--bord); border-radius:13px; padding:8px 11px; font-size:12.5px; line-height:1.45; }
  .sp-plan div { display:grid; grid-template-columns:16px 1fr; gap:6px; }
  .sp-plan div::before { content:"✦"; color:var(--a1); font-size:10px; transform:translateY(2px); }
  .sp-et { display:grid; grid-template-columns:46px 1fr; gap:9px; align-items:center; background:var(--verre); border:1px solid var(--bord);
           border-radius:13px; padding:7px 9px; }
  .sp-et .sp-v { width:46px; height:46px; border-radius:9px; background:rgba(255,255,255,.05); overflow:hidden; display:grid; place-items:center; font-size:18px; }
  .sp-et .sp-v img { width:100%; height:100%; object-fit:cover; }
  .sp-et b { font-size:12.5px; font-weight:600; display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .sp-et small { color:var(--doux); font-size:11px; display:block; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .sp-et .p-rail, .sp-rail { height:5px; border-radius:4px; background:rgba(255,255,255,.07); overflow:hidden; margin-top:5px; }
  .sp-rail i { display:block; height:100%; border-radius:4px; background:linear-gradient(90deg,var(--a1),var(--a2)); transition:width .8s ease; }
  .sp-et.fini .sp-rail i { background:var(--ok); }
  .sp-et.err .sp-rail i { background:#ff6e8a; }
  .sp-media { border-radius:14px; overflow:hidden; border:1px solid var(--bord); background:#000; }
  .sp-media video, .sp-media img { width:100%; display:block; max-height:300px; object-fit:contain; background:#000; }
  .sp-lora { display:grid; grid-template-columns:64px 1fr; gap:10px; align-items:center; background:var(--verre); border:1px solid var(--bord);
             border-radius:13px; padding:8px 10px; }
  .sp-lora .sp-v { width:64px; height:64px; border-radius:10px; overflow:hidden; background:rgba(255,255,255,.05); display:grid; place-items:center; font-size:20px; }
  .sp-lora .sp-v img, .sp-lora .sp-v video { width:100%; height:100%; object-fit:cover; }
  .sp-lora b { font-size:12.5px; display:block; }
  .sp-lora small { color:var(--doux); font-size:11px; display:block; margin:2px 0 6px; }
  .sp-lora .sp-go { padding:6px 10px; font-size:12.5px; flex:none; display:inline-block; }
  .sp-apercu { border-radius:12px; overflow:hidden; border:1px solid rgba(61,220,151,.4); }
  .sp-apercu img { width:100%; display:block; max-height:220px; object-fit:contain; background:#000; }
  `;
  if (!document.getElementById("sp-css")) {
    const st = document.createElement("style"); st.id = "sp-css"; st.textContent = css; document.head.appendChild(st);
  }
  // un fichier lâché à côté d'une zone ne doit jamais faire naviguer la fenêtre vers lui
  if (!window.__spDrop) {
    window.__spDrop = true;
    ["dragover", "drop"].forEach(t => window.addEventListener(t, ev => { if (ev.dataTransfer && [...(ev.dataTransfer.types || [])].includes("Files")) ev.preventDefault(); }));
  }
  const apercus = window.__spApercus = window.__spApercus || {};   // id d'envoi → aperçu local (affiché tout de suite)
  const QUAL = [["flash", "⚡ Éclair"], ["normal", "Normal"], ["hd", "HD"], ["soigne", "✨ Soigné"]];
  const FMT = [["port", "Portrait"], ["land", "Paysage"], ["square", "Carré"]];
  const DUREES = [5, 10, 20, 30, 60];
  const MOTS = { photo: "Photo", video: "Vidéo", cible: "Photo à modifier" };

  /* Le Studio entier, dans la fenêtre : la vraie page du Studio local, avec toutes ses options. Son cadre n'est jamais détruit
     tant que l'adresse ne change pas : il retrouve son travail en revenant dessus. */
  const css2 = document.createElement("style");
  css2.textContent = `#at-barre { display:flex; align-items:center; gap:8px; padding:2px 8px 7px; } #at-barre .sp-seg { flex:1; }
    #at-barre a { color:var(--doux); font-size:12px; cursor:pointer; } #at-barre a:hover { color:var(--encre); }`;
  document.head.appendChild(css2);
  const LOCAL = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//;
  const pont = () => { try { return window.pywebview && window.pywebview.api; } catch (_) { return null; } };
  let dedans = false;
  R.studio_complet = function (item, el) { el.innerHTML = ""; };
  window.atelierStudio = function (a) {
    const oui = !!a && a.genre === "studio_complet", lieu = document.getElementById("atelier");
    document.documentElement.classList.toggle("atelier", oui);
    if (oui !== dedans) {                       // il l'a demandé pour s'en servir : le clavier va dedans, et repart avec lui
      dedans = oui;
      const p = pont(); if (p && p.clavier) setTimeout(() => p.clavier(oui), oui ? 250 : 0);
    }
    if (!oui) return;
    const url = String((a.donnees || {}).url || "");
    if (!LOCAL.test(url)) return;
    let cadre = lieu.querySelector("iframe");
    if (!cadre) {
      lieu.innerHTML = `<div id="at-barre"><div class="sp-seg"><button data-at="rapide">Rapide</button><button class="on">Complet</button></div>
        <a data-at="recharger" title="Recharger le Studio">↻</a><a data-at="navigateur" title="L'ouvrir dans le navigateur">↗</a></div>
        <iframe title="Studio" allow="clipboard-read; clipboard-write; fullscreen; autoplay"></iframe>`;
      cadre = lieu.querySelector("iframe");
      lieu.querySelector('[data-at="rapide"]').onclick = () => act("studio_p_rapide", {});
      lieu.querySelector('[data-at="navigateur"]').onclick = () => act("studio_p_media", { quoi: "studio" });
      lieu.querySelector('[data-at="recharger"]').onclick = () => { cadre.src = cadre.dataset.url; };
    }
    const demande = String((a.donnees || {}).demande || "");      // une demande précise (prompt, LoRA) recharge ; « ouvre le studio » garde sa page
    if (!cadre.dataset.url || (demande && cadre.dataset.url !== url)) { cadre.dataset.url = url; cadre.src = url; }
  };

  R.studio_demande = function (item, el) {
    const ident = item.ident;
    let d = item.donnees || {}, rev = -1, envoi = {};
    const vivant = () => document.body.contains(el);

    function zone(role, titre, sous, requis) {
      const f = (d.fichiers || {})[role];
      const ic = f ? (f.video
          ? `${apercus[f.id] ? `<video src="${e(apercus[f.id])}" muted></video>` : `<img src="${e(f.vignette)}" alt="">`}<span class="sp-jouer">▶</span>`
          : `<img src="${e(apercus[f.id] || f.vignette)}" alt="">`)
        : (envoi[role] ? "⏳" : (role === "video" ? "🎬" : "🖼️"));
      return `<div class="sp-zone ${f ? "plein" : ""} ${requis ? "requis" : ""}" data-role="${role}">
        <div class="sp-ic">${ic}</div>
        <div class="sp-tx"><b>${e(titre)}</b><small>${f ? e(f.nom) : envoi[role] ? "Envoi au Studio…" : e(sous)}</small></div>
        ${f ? `<button class="sp-x" data-retirer="${role}" title="Retirer">✕</button>` : ""}</div>`;
    }
    const seg = (cle, liste, val) => `<div class="sp-seg" data-cle="${cle}">${liste.map(([k, t]) =>
      `<button data-v="${e(k)}" class="${String(val) === String(k) ? "on" : ""}">${e(t)}</button>`).join("")}</div>`;
    const coche = (cle, txt, on, off, petit) => `<div class="sp-coche ${on ? "on" : ""} ${off ? "off" : ""}" data-coche="${cle}"><i></i><span>${e(txt)}${petit ? ` <small>${e(petit)}</small>` : ""}</span></div>`;

    function vuePrep() {
      const auto = d.mode === "auto", video = d.want === "video", fs = d.fichiers || {};
      const zones = d.mode === "visage_video" ? [zone("photo", "Photo du visage", "Glisse ou clique", true), zone("video", "Vidéo à modifier", "Glisse ou clique", true)]
        : d.mode === "visage_photo" ? [zone("photo", "Photo du visage", "Glisse ou clique", true), zone("cible", "Photo à modifier", "Glisse ou clique", true)]
        : [zone("photo", d.besoin_photo ? `Photo${d.personne && /^[A-ZÀ-Ý]/.test(d.personne) ? " de " + d.personne : ""}` : "Photo de départ",
                d.besoin_photo ? "Glisse ou clique" : "Facultatif · glisse ou clique", !!d.besoin_photo)];
      const durees = DUREES.includes(+d.duree) ? DUREES : [...DUREES, +d.duree].sort((a, b) => a - b);
      return `<div class="sp">
        ${auto ? seg("want", [["video", "🎬 Vidéo"], ["image", "🖼️ Image"]], d.want) : `<div class="sp-note">${d.mode === "visage_video" ? "Le visage de la photo, posé sur la vidéo." : "Le visage de la photo, posé sur l'autre photo."}</div>`}
        ${auto ? `<div><div class="sp-l">Ce que tu veux</div><textarea data-prompt placeholder="Décris la création…">${e(d.prompt)}</textarea></div>` : ""}
        <div class="sp-zones ${zones.length === 1 ? "un" : ""}">${zones.join("")}</div>
        ${video && auto ? `<div><div class="sp-l">Durée</div>${seg("duree", durees.map(s => [s, s < 60 ? s + " s" : (s / 60) + " min"]), d.duree)}</div>` : ""}
        <div><div class="sp-l">Qualité</div>${seg("qualite", QUAL, d.qualite)}</div>
        ${auto ? `<div><div class="sp-l">Format</div>${seg("format", FMT, d.format)}</div>` : ""}
        <div>
          ${auto ? coche("visage", "Garder le visage", d.visage, false, d.visage ? "jamais de casque ni de masque" : "") : ""}
          ${auto ? coche("decor", "Garder le décor", d.decor, !fs.photo, !fs.photo ? "avec une photo" : "") : ""}
          ${auto && video ? coche("apercu", "Voir la photo transformée avant la vidéo", d.apercu, !fs.photo, !fs.photo ? "avec une photo" : "") : ""}
          ${auto ? coche("ameliorer", "Améliorer la photo d'abord", d.ameliorer && d.ameliorer_dispo, !d.ameliorer_dispo || !fs.photo,
                         !d.ameliorer_dispo ? "module à télécharger dans le Studio" : (!fs.photo ? "avec une photo" : "SeedVR2")) : ""}
          ${coche("devant", "Passer devant la file du Studio", d.devant)}
        </div>
        ${(d.notes || []).map(n => `<div class="sp-note">${e(n)}</div>`).join("")}
        ${d.message ? `<div class="sp-msg">${e(d.message)}</div>` : ""}
        ${d.manque && d.manque.length ? `<div class="sp-manque">Il manque : ${e(d.manque.join(", "))}.</div>` : ""}
        <div class="sp-ligne"><button class="sp-go" data-b="creer" ${(d.manque && d.manque.length) || d.etat === "envoi" ? "disabled" : ""}>
          ${d.etat === "envoi" ? "Envoi au Studio…" : "Créer ✨"}</button><button class="sp-sec" data-b="annuler">Annuler</button></div>
        <input type="file" hidden accept="image/*,video/*">
      </div>`;
    }

    function vueLora() {
      if (d.etat === "telechargement") {
        const dl = d.dl || {};
        return `<div class="sp"><div class="sp-plan"><div>${e(d.lora_nom || "LoRA")}</div></div>
          <div class="sp-et"><div class="sp-v">⬇</div><div><b>${e(dl.txt || "Téléchargement du LoRA…")}</b>
          <small>${dl.pct ? Math.round(dl.pct) + " %" : ""} · puis la création part toute seule</small>
          <div class="sp-rail"><i style="width:${Math.max(2, +dl.pct || 0)}%"></i></div></div></div>
          <div class="sp-ligne"><button class="sp-sec" data-b="annuler">Annuler</button></div></div>`;
      }
      return `<div class="sp">
        <div class="sp-note">Un LoRA pourrait aider : aucun LoRA installé ne fait ce mouvement.</div>
        ${(d.loras || []).map((l, i) => `<div class="sp-lora">
          <div class="sp-v">${l.video ? `<video src="${e(l.video)}" muted autoplay loop playsinline></video>` : l.image ? `<img src="${e(l.image)}" alt="">` : "🧩"}</div>
          <div><b>${e(l.name)}</b><small>${e([(l.why || []).join(", "), l.family, l.sizeMB ? Math.round(l.sizeMB) + " Mo" : ""].filter(Boolean).join(" · "))}</small>
          <button class="sp-go" data-lora="${i}">⬇ Télécharger et lancer</button></div></div>`).join("")}
        ${d.message ? `<div class="sp-msg">${e(d.message)}</div>` : ""}
        <div class="sp-ligne"><button class="sp-sec" data-lora="-1">Lancer sans LoRA</button><button class="sp-sec" data-b="annuler">Annuler</button></div>
      </div>`;
    }

    function vueSuivi() {
      const ls = d.lignes || [], der = ls[ls.length - 1] || {};
      const fini = d.etat === "fini" && der.media;
      const attente = ls.find(l => l.attend_accord);
      const avant = attente ? ls[ls.indexOf(attente) - 1] : null;
      return `<div class="sp">
        ${d.plan && d.plan.length && !fini ? `<div class="sp-plan">${d.plan.map(p => `<div>${e(p)}</div>`).join("")}</div>` : ""}
        ${attente ? `${avant && avant.media ? `<div class="sp-apercu"><img src="${e(avant.media)}" alt=""></div>` : ""}
           <div class="sp-ligne"><button class="sp-go attente" data-go="${e(attente.id)}">▶ Lancer la vidéo</button></div>
           <div class="sp-note">La photo te plaît ? Lance la vidéo (ou dis « lance la vidéo »). Sinon, annule.</div>` : ""}
        ${fini ? `<div class="sp-media">${der.out === "video" ? `<video src="${e(der.media)}" controls autoplay muted loop playsinline></video>` : `<img src="${e(der.media)}" alt="">`}</div>` : ""}
        ${ls.map(l => `<div class="sp-et ${l.statut === "done" ? "fini" : l.statut === "error" ? "err" : ""}">
            <div class="sp-v">${l.vignette ? `<img src="${e(l.vignette)}" alt="">` : (l.out === "video" ? "🎬" : "🖼️")}</div>
            <div><b>${e(l.label)}</b><small>${e(l.statut === "done" ? "✓ Prêt" : l.attend_accord ? "Attend ton accord" : [l.statut_txt, l.phase !== l.statut_txt ? l.phase : "", l.reste_txt].filter(Boolean).join(" · "))}</small>
            <div class="sp-rail"><i style="width:${Math.max(2, +l.pct || 0)}%"></i></div></div></div>`).join("")}
        ${d.etat === "erreur" ? `<div class="sp-msg">${e(d.erreur || "Erreur dans le Studio.")}</div>` : ""}
        ${d.etat === "abandon" ? `<div class="sp-note">${e(d.message || "Création annulée.")}</div>` : ""}
        <div class="sp-ligne">
          ${fini ? `<button class="sp-sec" data-b="grand">Plein écran ↗</button>` : ""}
          <button class="sp-sec" data-b="studio" title="Toutes les options du Studio, dans cette fenêtre">Studio complet</button>
          ${d.etat === "lance" ? `<button class="sp-sec" data-b="annuler">Annuler</button>` : ""}
        </div>
      </div>`;
    }

    function rendre() {
      const ta = el.querySelector("textarea[data-prompt]");
      if (ta && document.activeElement === ta) return;            // il tape : on ne casse pas sa saisie
      el.innerHTML = (d.etat === "prep" || d.etat === "envoi") ? `<div class="sp-seg sp-mode"><button class="on">Rapide</button><button data-b="studio"
          title="Toutes les options du Studio, dans cette fenêtre">Complet</button></div>` + vuePrep()
        : (d.etat === "lora" || d.etat === "telechargement") ? vueLora() : vueSuivi();
      brancher();
      window.dispatchEvent(new Event("resize"));
    }

    async function maj(champs) {
      const r = await act("studio_p_maj", { ident, champs });
      if (r && r.ok) { d = r.resultat; rev = d.rev; rendre(); }
    }

    function lire(fichier, role) {
      if (!fichier) return;
      const video = /^video\//.test(fichier.type) || /\.(mp4|mov|webm|mkv)$/i.test(fichier.name);
      role = role || (video ? "video" : (!(d.fichiers || {}).photo ? "photo" : (d.mode === "visage_photo" ? "cible" : "photo")));
      if (video) role = "video";
      envoi[role] = true; rendre();
      const lecteur = new FileReader();
      lecteur.onload = async () => {
        const r = await act("studio_p_fichier", { ident, role, nom: fichier.name, data: lecteur.result });
        envoi[role] = false;
        if (r && r.ok) {
          d = r.resultat; rev = d.rev;
          const f = Object.values(d.fichiers || {}).find(x => x.nom === fichier.name.slice(0, 60));
          if (f) apercus[f.id] = URL.createObjectURL(fichier);
        } else d = Object.assign({}, d, { message: (r && r.erreur) || "Envoi impossible." });
        rendre();
      };
      lecteur.onerror = () => { envoi[role] = false; d = Object.assign({}, d, { message: "Fichier illisible." }); rendre(); };
      lecteur.readAsDataURL(fichier);
    }

    function brancher() {
      const input = el.querySelector('input[type="file"]');
      let roleChoisi = null;
      if (input) input.onchange = () => { lire(input.files[0], roleChoisi); input.value = ""; };
      el.querySelectorAll(".sp-zone").forEach(z => {
        z.onclick = ev => { if (ev.target.closest("[data-retirer]")) return; roleChoisi = z.dataset.role;
          if (input) { input.accept = roleChoisi === "video" ? "video/*" : "image/*"; input.click(); } };
        z.ondragover = ev => { ev.preventDefault(); z.classList.add("survol"); };
        z.ondragleave = () => z.classList.remove("survol");
        z.ondrop = ev => { ev.preventDefault(); ev.stopPropagation(); z.classList.remove("survol");
          const fl = [...(ev.dataTransfer.files || [])]; if (!fl.length) return;
          lire(fl[0], z.dataset.role); fl.slice(1, 3).forEach(x => lire(x)); };
      });
      const racine = el.querySelector(".sp");
      if (racine && (d.etat === "prep")) {
        racine.ondragover = ev => ev.preventDefault();
        racine.ondrop = ev => { ev.preventDefault(); [...(ev.dataTransfer.files || [])].slice(0, 3).forEach(x => lire(x)); };
      }
      el.querySelectorAll("[data-retirer]").forEach(b => b.onclick = ev => { ev.stopPropagation(); maj({ retirer: b.dataset.retirer }); });
      el.querySelectorAll(".sp-seg[data-cle]").forEach(s => s.querySelectorAll("button").forEach(b => b.onclick = () => {
        const cle = s.dataset.cle; maj({ [cle]: cle === "duree" ? +b.dataset.v : b.dataset.v }); }));
      el.querySelectorAll("[data-coche]").forEach(c => c.onclick = () => {
        if (c.classList.contains("off")) return; maj({ [c.dataset.coche]: !c.classList.contains("on") }); });
      const ta = el.querySelector("textarea[data-prompt]");
      const clavier = oui => { try { const a = window.pywebview && window.pywebview.api; if (a && a.clavier) a.clavier(oui); } catch (_) {} };
      if (ta) { ta.onmousedown = () => clavier(true); ta.addEventListener("blur", () => clavier(false)); }
      if (ta) { let t = null; ta.oninput = () => { clearTimeout(t); t = setTimeout(() => act("studio_p_maj", { ident, champs: { prompt: ta.value } }), 400); };
                ta.onblur = () => maj({ prompt: ta.value }); }
      const b = n => el.querySelector(`[data-b="${n}"]`);
      if (b("creer")) b("creer").onclick = async () => {
        const champs = ta ? { prompt: ta.value } : {};
        d = Object.assign({}, d, { etat: "envoi" }); rendre();
        const r = await act("studio_p_lancer", { ident, champs });
        if (r && r.ok) { d = r.resultat; rev = d.rev; } else d = Object.assign({}, d, { etat: "prep", message: (r && r.erreur) || "Échec." });
        rendre();
      };
      if (b("annuler")) b("annuler").onclick = async () => { const r = await act("studio_p_annuler", { ident });
        if (r && r.ok) { d = r.resultat; rev = d.rev; rendre(); } };
      if (b("studio")) b("studio").onclick = () => act("studio_p_complet", { ident });
      if (b("grand")) b("grand").onclick = () => { const l = (d.lignes || []).slice(-1)[0]; if (l) act("studio_p_media", { quoi: "media", fichier: l.fichier }); };
      el.querySelectorAll("[data-lora]").forEach(g => g.onclick = async () => {
        g.disabled = true; g.textContent = "…";
        const r = await act("studio_p_lora", { ident, index: +g.dataset.lora });
        if (r && r.ok) { d = r.resultat; rev = d.rev; } rendre();
      });
      el.querySelectorAll("[data-go]").forEach(g => g.onclick = async () => {
        g.disabled = true; g.textContent = "…";
        const r = await act("studio_p_go", { ident, id: g.dataset.go });
        if (r && r.ok) { d = r.resultat; rev = d.rev; } rendre();
      });
    }

    rev = d.rev; rendre();
    (async function boucle() {                    // l'état tenu par Jarvis : voix, Studio, autre fenêtre
      while (vivant()) {
        await new Promise(r => setTimeout(r, 1500));
        if (!vivant()) break;
        const r = await act("studio_p_etat", { ident });
        if (r && r.ok && r.resultat && r.resultat.rev !== rev) { d = r.resultat; rev = d.rev; rendre(); }
        if (r && !r.ok && /n'existe plus/.test(r.erreur || "")) break;
      }
    })();
  };
})();
