/* Rendus ajoutés à l'encadré (0.40, intégrations) : alerte, alertes (tableau + réglages), telephone, mails_suivis.
   Chaque rendu reçoit (item, conteneur) ; action(nom, donnees) appelle Jarvis (POST /action, jeton compris). */
(function () {
  const R = window.RENDUS = window.RENDUS || {};
  const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const act = (nom, d) => (window.action ? window.action(nom, d) : Promise.resolve({ ok:false, erreur:"hors de Jarvis" }));
  const css = `
  .x-carte { background:var(--verre); border:1px solid var(--bord); border-radius:16px; padding:14px 16px; }
  .x-alerte { display:flex; gap:12px; align-items:flex-start; }
  .x-pastille { flex:none; width:34px; height:34px; border-radius:11px; display:grid; place-items:center; font-size:17px;
                background:rgba(255,178,92,.16); color:#ffb25c; }
  .x-msg { font-size:15px; font-weight:600; line-height:1.35; }
  .x-doux { color:var(--doux); font-size:12px; }
  .x-btn { all:unset; cursor:pointer; padding:7px 13px; border-radius:10px; font-size:12.5px; font-weight:600;
           background:var(--verre2); border:1px solid var(--bord); color:var(--encre); transition:background .2s, transform .15s; }
  .x-btn:hover { background:rgba(139,124,255,.22); transform:translateY(-1px); }
  .x-btn.x-plein { background:linear-gradient(90deg,var(--a1),var(--a2)); border-color:transparent; color:#fff; }
  .x-btn.x-danger:hover { background:rgba(255,110,138,.22); }
  .x-btn[disabled] { opacity:.45; pointer-events:none; }
  .x-barre-btn { display:flex; gap:7px; flex-wrap:wrap; margin-top:10px; }
  .x-champ { display:grid; grid-template-columns:1fr 150px; gap:10px; align-items:center; padding:8px 0;
             border-bottom:1px solid rgba(255,255,255,.05); }
  .x-champ:last-child { border-bottom:0; }
  .x-champ input[type=text] { all:unset; background:rgba(255,255,255,.06); border:1px solid var(--bord); border-radius:9px;
             padding:6px 9px; font:13px "Segoe UI",sans-serif; color:var(--encre); text-align:right; }
  .x-champ input[type=text]:focus { border-color:rgba(139,124,255,.6); }
  .x-champ input[type=checkbox] { justify-self:end; width:18px; height:18px; accent-color:#8b7cff; }
  .x-champ b { font-weight:600; font-size:13px; } .x-champ span { display:block; color:var(--doux); font-size:11.5px; }
  .x-toast { margin-top:8px; font-size:12px; color:var(--ok); min-height:16px; }
  .x-toast.x-err { color:#ff8a9e; }
  .x-h2 { font-size:11px; color:var(--doux); text-transform:uppercase; letter-spacing:.08em; margin:14px 0 6px; font-weight:600; }
  .x-qr { display:flex; gap:16px; align-items:center; flex-wrap:wrap; }
  .x-qr .x-code { background:#fff; border-radius:14px; padding:8px; line-height:0; box-shadow:0 8px 30px rgba(0,0,0,.35); }
  .x-qr .x-code svg { width:180px; height:180px; }
  .x-url { font:12px Consolas,monospace; color:var(--a3); word-break:break-all; }
  .x-fichier { display:flex; justify-content:space-between; gap:10px; padding:6px 0; border-bottom:1px solid rgba(255,255,255,.05); }
  .x-fichier:last-child { border-bottom:0; }
  .x-ok { width:42px; height:42px; border-radius:50%; display:grid; place-items:center; font-size:22px;
          background:rgba(61,220,151,.15); color:var(--ok); flex:none; }
  .x-tourne { width:22px; height:22px; border-radius:50%; border:3px solid rgba(255,255,255,.12); border-top-color:var(--a1);
              animation:x-tour 0.9s linear infinite; flex:none; }
  @keyframes x-tour { to { transform:rotate(360deg); } }
  .x-mail { display:grid; grid-template-columns:34px 1fr auto; gap:10px; align-items:center; cursor:pointer;
            background:var(--verre); border:1px solid var(--bord); border-radius:12px; padding:9px 11px;
            transition:background .2s, border-color .2s, transform .2s; }
  .x-mail:hover { background:var(--verre2); border-color:rgba(139,124,255,.35); transform:translateY(-1px); }
  .x-avatar { width:34px; height:34px; border-radius:50%; display:grid; place-items:center; font-weight:700; font-size:14px;
              color:#fff; }
  .x-mail .x-de { font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .x-mail .x-sujet { font-size:12.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .x-mail .x-extrait { color:var(--doux); font-size:11.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .x-age { color:var(--doux); font-size:11px; text-align:right; white-space:nowrap; }
  .x-puce { display:inline-block; margin-top:3px; font-size:10px; padding:0 6px; border-radius:20px; line-height:15px;
            color:var(--a1); border:1px solid currentColor; }
  .x-texte { white-space:pre-wrap; font-size:13px; line-height:1.5; max-height:220px; overflow:auto; padding:10px 12px;
             background:rgba(0,0,0,.18); border-radius:12px; border:1px solid rgba(255,255,255,.05); }
  .x-brouillon { width:100%; min-height:150px; resize:vertical; box-sizing:border-box; background:rgba(255,255,255,.05);
                 border:1px solid rgba(139,124,255,.35); border-radius:12px; padding:10px 12px; color:var(--encre);
                 font:13px/1.5 "Segoe UI",sans-serif; outline:none; }
  .x-brouillon:focus { border-color:rgba(139,124,255,.75); box-shadow:0 0 0 3px rgba(139,124,255,.15); }
  .x-fantome { height:120px; border-radius:12px; background:linear-gradient(90deg,var(--verre) 0%,var(--verre2) 40%,var(--verre) 80%);
               background-size:300% 100%; animation:brille 1.4s linear infinite; }
  .x-retour { all:unset; cursor:pointer; color:var(--doux); font-size:12px; margin-bottom:8px; display:inline-block; }
  .x-retour:hover { color:var(--encre); }`;
  if (!document.getElementById("x-style")) {
    const st = document.createElement("style"); st.id = "x-style"; st.textContent = css;
    (document.head || document.documentElement).appendChild(st);
  }
  const jauge = (pct, couleur) => `<div class="jauge"><i data-l="${Math.max(2, Math.min(100, +pct || 0))}"${couleur ? ` style="background:${couleur}"` : ""}></i></div>`;
  const animer = el => requestAnimationFrame(() => requestAnimationFrame(() =>
    el.querySelectorAll("[data-l]").forEach(x => x.style.width = x.dataset.l + "%")));
  const teinte = p => p >= 90 ? "linear-gradient(90deg,#ff6e8a,#ff3d6e)" : p >= 75 ? "linear-gradient(90deg,#ffb25c,#ff6e8a)" : "";

  /* --- une alerte ------------------------------------------------------------------------------- */
  R.alerte = (item, el) => {
    const d = item.donnees || {};
    const icone = { claude_semaine:"◔", claude_5h:"◔", mails_suivis:"✉", carte_temperature:"♨" }[d.cle] || (String(d.cle || "").startsWith("disque") ? "◉" : "!");
    el.innerHTML = `<div class="x-carte"><div class="x-alerte"><div class="x-pastille">${icone}</div><div style="flex:1;min-width:0">
      <div class="x-msg">${e(d.message)}</div>
      ${d.jauge != null ? `<div class="x-doux" style="margin-top:8px">${e(d.legende || "")} · ${Math.round(d.jauge)} ${e(d.unite || "%")}</div>${jauge(d.jauge, teinte(d.jauge))}` : ""}
      ${d.detail ? `<div class="x-doux" style="margin-top:6px">${e(d.detail)}</div>` : ""}
      <div class="x-barre-btn"><button class="x-btn" data-x="regler">Régler les alertes</button></div></div></div></div><div class="x-suite"></div>`;
    animer(el);
    el.querySelector('[data-x="regler"]').onclick = async () => {
      const r = await act("alertes_etat", {});
      if (r.ok) R.alertes({ donnees: r.resultat }, el); else el.querySelector(".x-suite").innerHTML = `<div class="x-toast x-err">${e(r.erreur)}</div>`;
    };
  };

  /* --- tableau des alertes et réglages -------------------------------------------------------- */
  const CHAMPS = [
    ["claude_semaine", "Forfait Claude · semaine", "en % de la limite, ex. 25, 50, 75, 90", "liste"],
    ["claude_5h", "Forfait Claude · 5 heures", "vide = pas d'alerte, ex. 80, 95", "liste"],
    ["disque_go", "Espace disque", "Go libres restants, ex. 50, 20, 10", "liste"],
    ["carte_temperature", "Carte graphique", "°C (0 = coupé)", "texte"],
    ["mails_suivis", "Mails suivis sans réponse", "un rappel par jour", "case"],
    ["mails_heure", "Heure du rappel des mails", "HH:MM", "texte"],
    ["silence", "Silence de nuit", "pas de voix, ex. 22:30-08:00", "texte"],
    ["voix", "Dire les alertes à voix haute", "sinon notification seule", "case"],
  ];
  R.alertes = (item, el) => {
    const d = item.donnees || {}, c = d.claude || {}, r = d.reglages || {};
    const tuiles = [];
    if (c.semaine != null) tuiles.push(`<div class="tuile"><b>${Math.round(c.semaine)} %</b><span>forfait Claude · semaine${c.semaine_fin_txt ? " · zéro " + e(c.semaine_fin_txt) : ""}</span>${jauge(c.semaine, teinte(c.semaine))}</div>`);
    if (c.cinq_heures != null) tuiles.push(`<div class="tuile"><b>${Math.round(c.cinq_heures)} %</b><span>limite des 5 heures${c.cinq_heures_fin_txt ? " · zéro " + e(c.cinq_heures_fin_txt) : ""}</span>${jauge(c.cinq_heures, teinte(c.cinq_heures))}</div>`);
    for (const x of d.disques || []) {
      const occ = 100 - x.libre_go / Math.max(x.total_go, 1) * 100;
      tuiles.push(`<div class="tuile"><b>${e(x.libre_txt)} Go</b><span>libres sur ${e(x.disque)} (${e(x.total_txt)} Go)</span>${jauge(occ, teinte(occ))}</div>`);
    }
    const val = k => Array.isArray(r[k]) ? r[k].join(", ") : (r[k] ?? "");
    const champs = CHAMPS.map(([k, nom, aide, genre]) => `<div class="x-champ"><div><b>${e(nom)}</b><span>${e(aide)}</span></div>
      ${genre === "case" ? `<input type="checkbox" data-k="${k}" ${r[k] ? "checked" : ""}>` : `<input type="text" data-k="${k}" value="${e(val(k))}">`}</div>`).join("");
    el.innerHTML = (tuiles.length ? `<div class="hero entree">${tuiles.join("")}</div>` : "")
      + (d.claude_indispo ? `<div class="note">Usage Claude illisible : ${e(d.claude_indispo)}</div>` : "")
      + `<div class="x-h2">Me prévenir</div><div class="x-carte">${champs}</div><div class="x-toast"></div>`;
    animer(el);
    const toast = el.querySelector(".x-toast");
    el.querySelectorAll("[data-k]").forEach(inp => inp.onchange = async () => {
      const valeur = inp.type === "checkbox" ? (inp.checked ? "oui" : "non") : inp.value;
      const res = await act("alertes_regler", { cle: inp.dataset.k, valeur });
      toast.classList.toggle("x-err", !res.ok);
      toast.textContent = res.ok ? res.resultat.message : res.erreur;
    });
  };

  /* --- envoi au téléphone --------------------------------------------------------------------- */
  const listeFichiers = f => (f || []).map(x => `<div class="x-fichier"><span>${e(x.nom)}</span><span class="x-doux">${e(x.taille)}</span></div>`).join("");
  R.telephone = (item, el) => {
    const d = item.donnees || {};
    if (d.etat === "qr") {
      el.innerHTML = `<div class="x-carte"><div class="x-qr"><div class="x-code">${d.qr || ""}</div><div style="flex:1;min-width:180px">
        <div class="x-msg">Scanne avec l'appareil photo</div><div class="x-doux" style="margin:4px 0 8px">${e(d.raison || "")} : le fichier t'attend sur cette page pendant 30 minutes.</div>
        <div class="x-url">${e(d.url)}</div></div></div>
        <div class="x-h2">Fichiers</div>${listeFichiers(d.fichiers)}<div class="note">${e(d.aide || "")}</div></div>`;
    } else if (d.etat === "attente") {
      el.innerHTML = `<div class="x-carte"><div class="x-alerte"><div class="x-tourne"></div><div><div class="x-msg">Accepte sur ton téléphone</div>
        <div class="x-doux">${e(d.appareil || "")} · astuce : LocalSend, onglet Recevoir, « Enregistrement rapide » pour ne plus avoir à valider</div></div></div>
        <div class="x-h2">Fichiers</div>${listeFichiers(d.fichiers)}</div>`;
    } else {
      el.innerHTML = `<div class="x-carte"><div class="x-alerte"><div class="x-ok">✓</div><div><div class="x-msg">Arrivé sur ${e(d.appareil || "ton téléphone")}</div>
        <div class="x-doux">dans le dossier de réception de LocalSend (Téléchargements par défaut)</div></div></div>
        <div class="x-h2">Fichiers</div>${listeFichiers(d.fichiers)}</div>`;
    }
  };

  /* --- mails suivis : liste → mail complet + brouillon → Envoyer / Ignorer -------------------- */
  const COUL = ["#8b7cff", "#ff6e8a", "#4cc9f0", "#3ddc97", "#f5b14c", "#ff9f5a", "#7aa2ff"];
  const couleur = s => COUL[[...String(s || "?")].reduce((a, c) => a + c.charCodeAt(0), 0) % COUL.length];
  R.mails_suivis = (item, el) => {
    const d = item.donnees || {};
    let items = (d.items || []).slice();
    const liste = (msg) => {
      if (!d.connecte && d.connecte !== undefined) {
        el.innerHTML = `<div class="x-carte"><div class="x-alerte"><div class="x-pastille">✉</div><div><div class="x-msg">Gmail n'est pas encore connecté</div>
          <div class="x-doux" style="margin-top:6px;line-height:1.5">${e(d.guide || "")}</div></div></div></div>`;
        return;
      }
      if (!items.length) {
        el.innerHTML = `<div class="x-carte"><div class="x-alerte"><div class="x-ok">✓</div><div><div class="x-msg">${e(msg || "Aucun mail suivi en attente")}</div>
          <div class="x-doux">Tout est à jour.</div></div></div></div>`;
        return;
      }
      el.innerHTML = (msg ? `<div class="x-toast">${e(msg)}</div>` : "") + `<div class="liste">${items.map((m, i) => `
        <div class="x-mail entree" style="animation-delay:${60 + i * 50}ms" data-id="${e(m.id)}">
          <div class="x-avatar" style="background:${couleur(m.de)}">${e((m.de || "?").trim().charAt(0).toUpperCase())}</div>
          <div style="min-width:0"><div class="x-de">${e(m.de)}</div><div class="x-sujet">${e(m.sujet)}</div><div class="x-extrait">${e(m.extrait)}</div></div>
          <div class="x-age">${e(m.age)}${m.brouillon ? `<br><span class="x-puce">brouillon</span>` : ""}</div></div>`).join("")}</div>`;
      el.querySelectorAll("[data-id]").forEach(x => x.onclick = () => ouvrir(x.dataset.id));
    };
    const detail = (m) => {
      el.innerHTML = `<button class="x-retour">‹ Tous les mails suivis</button>
        <div class="x-carte"><div class="x-alerte"><div class="x-avatar" style="background:${couleur(m.de)}">${e((m.de || "?").trim().charAt(0).toUpperCase())}</div>
          <div style="min-width:0;flex:1"><div class="x-msg">${e(m.sujet || "(sans objet)")}</div><div class="x-doux">${e(m.de)}${m.adresse && !String(m.de).includes(m.adresse) ? " · " + e(m.adresse) : ""} · ${e(m.date)}${m.age ? " · " + e(m.age) : ""}</div></div></div>
          <div class="x-texte" style="margin-top:10px">${e(m.texte)}</div></div>
        <div class="x-h2">Ma réponse (modifiable)</div>
        <textarea class="x-brouillon" spellcheck="true">${e(m.brouillon)}</textarea>
        <div class="x-barre-btn"><button class="x-btn x-plein" data-b="envoyer">Envoyer</button><button class="x-btn" data-b="modifier">Modifier</button>
          <button class="x-btn" data-b="rediger">Réécrire</button><button class="x-btn x-danger" data-b="ignorer">Ignorer</button></div>
        <div class="x-toast"></div>`;
      const zone = el.querySelector(".x-brouillon"), toast = el.querySelector(".x-toast");
      const dire = (t, err) => { toast.classList.toggle("x-err", !!err); toast.textContent = t; };
      let minuterie;
      zone.oninput = () => { clearTimeout(minuterie); minuterie = setTimeout(() => act("mail_brouillon", { id: m.id, corps: zone.value }), 600); };
      el.querySelector(".x-retour").onclick = () => liste();
      el.querySelector('[data-b="modifier"]').onclick = () => { zone.focus(); zone.setSelectionRange(zone.value.length, zone.value.length); };
      el.querySelector('[data-b="rediger"]').onclick = async (ev) => {
        ev.target.disabled = true; dire("Je réécris…");
        const r = await act("mail_rediger", { id: m.id });
        ev.target.disabled = false;
        if (r.ok) { zone.value = r.resultat.brouillon; dire("Nouvelle proposition."); } else dire(r.erreur, true);
      };
      el.querySelector('[data-b="envoyer"]').onclick = async (ev) => {
        if (!zone.value.trim()) return dire("Le brouillon est vide.", true);
        el.querySelectorAll(".x-btn").forEach(b => b.disabled = true); dire("Envoi…");
        const r = await act("mail_envoyer", { id: m.id, corps: zone.value });
        if (!r.ok) { el.querySelectorAll(".x-btn").forEach(b => b.disabled = false); return dire(r.erreur, true); }
        items = items.filter(x => x.id !== m.id);
        liste(r.resultat.message);
      };
      el.querySelector('[data-b="ignorer"]').onclick = async () => {
        const r = await act("mail_ignorer", { id: m.id });
        items = items.filter(x => x.id !== m.id);
        liste(r.ok ? "Mail ignoré (il ne reviendra plus dans la liste)." : r.erreur);
      };
    };
    const ouvrir = async (id) => {
      const m = items.find(x => x.id === id) || {};
      el.innerHTML = `<button class="x-retour">‹ Tous les mails suivis</button><div class="x-carte"><div class="x-msg">${e(m.sujet || "")}</div>
        <div class="x-doux">${e(m.de || "")}</div></div><div class="x-h2">Je rédige une réponse…</div><div class="x-fantome"></div>`;
      el.querySelector(".x-retour").onclick = () => liste();
      const r = await act("mail_ouvrir", { id });
      if (r.ok) { m.brouillon = true; detail(r.resultat); }
      else liste("Impossible d'ouvrir ce mail : " + r.erreur);
    };
    if (d.detail) detail(d.detail); else liste();
  };
})();

// --- F applis --- (mini-applications : aperçu « appli », boutons Installer / Modifier / Jeter ; jarvis/applis.py)
(function () {
  window.RENDUS = window.RENDUS || {};
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  function style() {
    if (document.getElementById("ap-style")) return;
    const s = document.createElement("style");
    s.id = "ap-style";
    s.textContent = `
      .ap-tete { display:flex; gap:12px; align-items:center; margin:2px 0 10px; }
      .ap-ico { width:42px; height:42px; border-radius:12px; display:grid; place-items:center; font-size:22px; flex:none;
                background:linear-gradient(135deg, var(--a1,#8b7cff), var(--a2,#ff6e8a)); box-shadow:0 6px 20px rgba(139,124,255,.35); }
      .ap-desc { color:var(--doux,#9097ab); font-size:12.5px; line-height:1.4; }
      .ap-puces { display:flex; gap:6px; margin-top:4px; flex-wrap:wrap; }
      .ap-puce { font-size:10.5px; letter-spacing:.04em; padding:2px 8px; border-radius:99px; background:rgba(255,255,255,.06);
                 color:var(--doux,#9097ab); border:1px solid rgba(255,255,255,.07); }
      .ap-puce.ok { color:#3ddc97; border-color:rgba(61,220,151,.3); background:rgba(61,220,151,.08); }
      .ap-cadre { position:relative; border-radius:14px; overflow:hidden; border:1px solid rgba(255,255,255,.09);
                  background:#0d0f16; box-shadow:0 10px 30px rgba(0,0,0,.35); }
      .ap-cadre iframe { display:block; width:100%; height:340px; border:0; background:#0d0f16; }
      .ap-boutons { display:flex; gap:8px; margin-top:12px; }
      .ap-b { all:unset; cursor:pointer; padding:9px 14px; border-radius:11px; font-weight:600; font-size:13px; text-align:center;
              background:rgba(255,255,255,.06); border:1px solid rgba(255,255,255,.09); color:var(--encre,#eef0f7);
              transition:transform .15s, background .15s, box-shadow .15s; }
      .ap-b:hover { background:rgba(255,255,255,.1); transform:translateY(-1px); }
      .ap-b.principal { flex:1; background:linear-gradient(135deg, var(--a1,#8b7cff), var(--a2,#ff6e8a)); border-color:transparent;
                        box-shadow:0 6px 18px rgba(139,124,255,.35); }
      .ap-b.principal:hover { box-shadow:0 8px 24px rgba(255,110,138,.4); }
      .ap-b.danger:hover { background:rgba(255,110,138,.16); color:#fff; }
      .ap-b[disabled] { opacity:.45; pointer-events:none; }
      .ap-etat { min-height:18px; margin-top:8px; font-size:12px; color:var(--doux,#9097ab); }
      .ap-etat.ok { color:#3ddc97; } .ap-etat.ko { color:#ff6e8a; }
      .ap-travail { border-radius:14px; height:220px; position:relative; overflow:hidden; border:1px solid rgba(255,255,255,.08);
                    background:rgba(255,255,255,.03); }
      .ap-travail::after { content:""; position:absolute; inset:0; transform:translateX(-100%);
                    background:linear-gradient(90deg, transparent, rgba(139,124,255,.16), rgba(255,110,138,.12), transparent);
                    animation:ap-balaye 1.6s ease-in-out infinite; }
      @keyframes ap-balaye { to { transform:translateX(100%); } }
      .ap-note { color:var(--doux,#9097ab); font-size:12.5px; margin-top:10px; }
    `;
    document.head.appendChild(s);
  }

  window.RENDUS.appli = function (item, el) {
    style();
    const d = item.donnees || {};
    if (d.etat === "travail") {
      el.innerHTML = `<div class="ap-travail"></div><div class="ap-note">${esc(d.message || "Je prépare l'outil…")}</div>`;
      return;
    }
    if (d.etat === "erreur" || d.etat === "jete") {
      el.innerHTML = `<div class="ap-note">${esc(d.message || (d.etat === "jete" ? "Brouillon jeté." : "Problème."))}</div>`;
      return;
    }
    const installee = d.etat === "installee";
    const qui = d.qui === "claude" ? "Claude" : d.qui ? "IA locale" : "";
    el.innerHTML = `
      <div class="ap-tete"><div class="ap-ico">${esc(d.emoji || "✨")}</div>
        <div><div class="ap-desc">${esc(d.description || "Ton outil sur mesure.")}</div>
        <div class="ap-puces">${installee ? '<span class="ap-puce ok">Installée</span>' : '<span class="ap-puce">Aperçu</span>'}
          <span class="ap-puce">v${esc(d.version || 1)}</span>${qui ? `<span class="ap-puce">${esc(qui)}</span>` : ""}</div></div></div>
      <div class="ap-cadre"><iframe sandbox="allow-scripts allow-forms allow-modals" referrerpolicy="no-referrer"
        title="Aperçu de l'outil"></iframe></div>
      <div class="ap-boutons">
        ${installee ? '<button class="ap-b principal" data-a="appli_ouvrir">Ouvrir</button>'
                    : '<button class="ap-b principal" data-a="appli_installer">Installer sur le PC</button>'}
        <button class="ap-b" data-a="appli_modifier">Modifier</button>
        ${installee ? "" : '<button class="ap-b danger" data-a="appli_jeter">Jeter</button>'}
      </div>
      <div class="ap-etat">${esc(d.message || "")}</div>`;
    el.querySelector("iframe").srcdoc = d.html || "";
    const etat = el.querySelector(".ap-etat");
    el.querySelectorAll("[data-a]").forEach(b => b.onclick = async () => {
      const nom = b.dataset.a;
      el.querySelectorAll("[data-a]").forEach(x => x.disabled = true);
      etat.className = "ap-etat";
      etat.textContent = { appli_installer: "J'installe…", appli_jeter: "Je jette le brouillon…",
                           appli_ouvrir: "J'ouvre…", appli_modifier: "" }[nom] || "";
      const r = window.action ? await window.action(nom, { nom: d.nom }) : { ok:false, erreur:"encadré hors ligne" };
      const texte = r.ok ? ((r.resultat && r.resultat.texte) || "C'est fait.") : (r.erreur || "Échec.");
      etat.textContent = texte.replace(/^ERREUR : /, "");
      etat.className = "ap-etat " + (r.ok && !/^ERREUR/.test(texte) ? "ok" : "ko");
      el.querySelectorAll("[data-a]").forEach(x => x.disabled = false);
    });
  };
})();
// --- fin F applis ---
