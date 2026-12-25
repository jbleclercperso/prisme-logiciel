/* Documents et petites cartes de l'encadré (0.45). Le modèle écrit un markdown simple ; ici il devient une page :
   titre, sommaire, étapes à cocher, chronologie, personnages, tableaux, encadrés « à retenir », code coloré.
   Le document s'écrit en direct : seul le bloc qui change est redessiné, le reste ne bouge pas.
   Tout le texte est échappé : une page web lue par Jarvis ne peut rien injecter ici.
   Les mêmes blocs sont lus par document_export.py (Word). */
(function () {
  const R = window.RENDUS = window.RENDUS || {};
  const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const plat = s => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[’]/g, "'");
  const act = (nom, d) => (window.action ? window.action(nom, d) : Promise.resolve({ ok:false }));

  const css = `
  :root { --p0:#a99dff; --p1:#7cc4ff; --p2:#7fd6a8; --p3:#f2b872; --p4:#f39ab0; --p5:#9fd3d6; --p6:#d3b1f2; }
  html.clair { --p0:#5b4bd6; --p1:#0b62ad; --p2:#0f7a4d; --p3:#8f5200; --p4:#b52c50; --p5:#0c6b70; --p6:#7a3fb0; }
  .doc { --m:clamp(20px, 6vw, 44px); font-size:calc(16px * var(--z)); line-height:1.62; color:var(--texte); padding:14px var(--m) 56px; font-family:var(--corps);
         font-variant-numeric:lining-nums; overflow-wrap:break-word; hyphens:manual; }
  .doc .corps-doc { max-width:42.5em; margin:0 auto; position:relative; }
  .doc .d-meta { font-size:.8em; color:var(--tres-doux); margin:0 0 .75em; font-variant-numeric:tabular-nums; }
  .doc h1 { font:600 2em/1.14 var(--titre); letter-spacing:-.022em; color:var(--encre); margin:0 0 .3em; text-wrap:balance; }
  .doc .d-sous { font-size:1.06em; line-height:1.45; color:var(--doux); margin:0 0 1.5em; text-wrap:pretty; }
  .doc h2 { font:600 1.36em/1.25 var(--titre); letter-spacing:-.012em; color:var(--encre); margin:2em 0 .55em; text-wrap:balance; scroll-margin-top:14px; }
  .doc h3 { font:600 1.06em/1.35 var(--titre); color:var(--encre); margin:1.6em 0 .35em; scroll-margin-top:14px; }
  .doc h4 { font:600 .95em/1.35 var(--corps); color:var(--doux); margin:1.4em 0 .3em; }
  .doc p { margin:0 0 .95em; text-wrap:pretty; }
  .doc strong { font-weight:600; color:var(--encre); }
  sup { font-size:.66em; line-height:0; position:relative; top:-.46em; vertical-align:baseline; margin-left:.04em; }
  .doc em { font-style:italic; }
  .doc a { color:var(--accent); text-decoration:underline; text-decoration-color:color-mix(in srgb, var(--accent) 40%, transparent); text-underline-offset:.18em; }
  .doc a:hover { text-decoration-color:currentColor; }
  .doc code { font:.88em/1.5 var(--mono); background:var(--verre2); border-radius:5px; padding:.12em .38em; color:var(--encre); overflow-wrap:anywhere; }
  .doc .b { display:block; }
  .doc .b.nait { animation:d-nait .32s ease-out; }
  @keyframes d-nait { from { opacity:0; } }
  .doc ul.d-ul, .doc ol.d-ol { margin:0 0 1.1em; padding:0; list-style:none; }
  .doc ul.d-ul > li { position:relative; padding-left:1.25em; margin:.42em 0; }
  .doc ul.d-ul > li::before { content:""; position:absolute; left:.18em; top:.68em; width:.32em; height:.32em; border-radius:50%; background:var(--tres-doux); }
  .doc li ul { margin:.3em 0 .5em; padding:0; list-style:none; }
  .doc li ul li { position:relative; padding-left:1.1em; margin:.25em 0; color:var(--doux); }
  .doc li ul li::before { content:"–"; position:absolute; left:0; color:var(--tres-doux); }
  /* étapes : le numéro se coche */
  .doc ol.d-ol { counter-reset:n; }
  .doc ol.d-ol > li { position:relative; padding:.1em 0 .1em 2.5em; margin:.8em 0; min-height:1.75em; }
  .doc ol.d-ol > li > .n { all:unset; box-sizing:border-box; position:absolute; left:0; top:.06em; width:1.72em; height:1.72em; border-radius:50%; display:grid; place-items:center; cursor:pointer;
         font:600 .86em/1 var(--titre); font-variant-numeric:tabular-nums; color:var(--encre); background:var(--verre2); transition:background .15s, color .15s; }
  .doc ol.d-ol > li > .n:hover { background:var(--encre); color:var(--fond); }
  .doc ol.d-ol > li.fait > .n { background:var(--ok); color:#06140d; }
  .doc ol.d-ol > li.fait > .t, .doc .d-case.fait span { color:var(--tres-doux); }
  .doc ol.d-ol > li.fait > .t strong, .doc .d-case.fait strong { color:inherit; }
  .doc .d-cases { margin:0 0 1.2em; }
  .doc .d-case { display:grid; grid-template-columns:1.2em 1fr; gap:.7em; align-items:start; padding:.38em 0; cursor:pointer; }
  .doc .d-case i { width:1.14em; height:1.14em; margin-top:.24em; border-radius:.32em; border:1.5px solid var(--tres-doux); display:grid; place-items:center; transition:background .15s, border-color .15s; }
  .doc .d-case:hover i { border-color:var(--encre); }
  .doc .d-case.fait i { background:var(--ok); border-color:var(--ok); }
  .doc .d-case.fait i::after { content:""; width:.28em; height:.56em; border:solid #06140d; border-width:0 .14em .14em 0; transform:translateY(-.06em) rotate(45deg); }
  .doc .d-case.fait span { text-decoration:line-through; text-decoration-color:color-mix(in srgb, currentColor 55%, transparent); }
  /* définitions et personnages */
  .doc dl.d-dl { margin:0 0 1.2em; border-top:1px solid var(--bord); }
  .doc dl.d-dl > div { display:grid; grid-template-columns:minmax(7em, 30%) 1fr; gap:.2em 1.4em; padding:.72em 0; border-bottom:1px solid var(--bord); }
  .doc dl.d-dl dt { font-weight:600; color:var(--encre); line-height:1.5; }
  .doc dl.d-dl dd { margin:0; line-height:1.5; }
  .doc .d-gens { display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 17em), 1fr)); gap:.3em 1.8em; margin:0 0 1.3em; }
  .doc .d-gens > div { display:grid; grid-template-columns:2.5em 1fr; gap:.85em; padding:.6em 0; align-items:start; }
  .doc .d-gens i { width:2.5em; height:2.5em; border-radius:50%; display:grid; place-items:center; font:600 .84em/1 var(--titre); font-style:normal; letter-spacing:.02em; width:2.9em; height:2.9em; }
  .doc .d-gens b { display:block; font-weight:600; color:var(--encre); line-height:1.35; }
  .doc .d-gens span { font-size:.94em; line-height:1.5; display:block; }
  /* chronologie */
  .doc .d-temps { margin:.2em 0 1.4em; }
  .doc .d-temps > div { display:grid; grid-template-columns:minmax(3.2em, max-content) 1px 1fr; gap:0 1.15em; }
  .doc .d-temps.long > div { grid-template-columns:9.6em 1px 1fr; }
  .doc .d-temps time { font:600 .98em/1.5 var(--titre); color:var(--encre); font-variant-numeric:tabular-nums; text-align:right; padding:.15em 0 1em; min-width:3.2em; }
  .doc .d-temps u { background:var(--bord); position:relative; text-decoration:none; }
  .doc .d-temps u::before { content:""; position:absolute; left:-4px; top:.62em; width:9px; height:9px; border-radius:50%; background:var(--fond); border:2px solid var(--doux); box-sizing:border-box; }
  .doc .d-temps > div:first-child u::after { content:""; position:absolute; left:-1px; top:0; height:.6em; width:3px; background:var(--fond); }
  .doc .d-temps > div:last-child u { background:linear-gradient(var(--bord) 1em, transparent 1em); }
  .doc .d-temps p { margin:0; padding:.12em 0 1.05em; }
  /* chiffres clés */
  .doc .d-chiffres { display:grid; grid-template-columns:repeat(auto-fit, minmax(8.5em, 1fr)); gap:1.1em 1.6em; margin:.3em 0 1.5em; padding:1em 0; border-block:1px solid var(--bord); }
  .doc .d-chiffres b { display:block; font:600 1.7em/1.15 var(--titre); letter-spacing:-.02em; color:var(--encre); font-variant-numeric:tabular-nums; }
  .doc .d-chiffres span { font-size:.88em; line-height:1.4; color:var(--doux); display:block; margin-top:.2em; }
  /* pour et contre */
  .doc .d-duo { display:grid; grid-template-columns:repeat(auto-fit, minmax(min(100%, 15.5em), 1fr)); gap:.8em; margin:1.2em 0 1.4em; }
  .doc .d-duo > div { background:var(--surface); border-radius:12px; padding:1em 1.15em .9em; }
  .doc .d-duo h3 { margin:0 0 .5em; }
  .doc .d-duo ul { list-style:none; margin:0; padding:0; }
  .doc .d-duo li { position:relative; padding-left:1.45em; margin:.45em 0; line-height:1.5; font-size:.96em; }
  .doc .d-duo li::before { position:absolute; left:.05em; font-weight:600; content:"+"; color:var(--ok); }
  .doc .d-duo .moins li::before { content:"−"; color:var(--a2); }
  /* encadrés et citations */
  .doc .d-note { background:var(--surface); border-radius:12px; padding:1em 1.25em 1.05em; margin:1.6em 0; }
  .doc .d-note b.q { display:block; font:600 .82em/1.3 var(--corps); color:var(--accent); margin-bottom:.35em; }
  .doc .d-note.attention b.q { color:#ffb454; } html.clair .doc .d-note.attention b.q { color:#9a5b00; }
  .doc .d-note p { margin:0; color:var(--encre); font-size:1.03em; line-height:1.52; } .doc .d-note p + p { margin-top:.6em; }
  .doc blockquote { margin:1.6em 0; padding:0 0 0 1.5em; position:relative; font:400 1.16em/1.5 var(--titre); color:var(--encre); }
  .doc blockquote::before { content:"«"; position:absolute; left:0; top:-.08em; font-size:1.25em; line-height:1.2; color:var(--tres-doux); }
  .doc blockquote p { margin:0; } .doc blockquote footer { font:400 .78em/1.4 var(--corps); color:var(--doux); margin-top:.5em; }
  /* tableaux */
  .doc .d-tab { margin:1.1em 0 1.6em; overflow:auto; max-height:min(78vh, 46em); border-radius:12px; border:1px solid var(--bord); scrollbar-width:thin; background:var(--fond); }
  .doc .d-tab.suite { -webkit-mask-image:linear-gradient(90deg, #000 calc(100% - 34px), rgba(0,0,0,.18)); mask-image:linear-gradient(90deg, #000 calc(100% - 34px), rgba(0,0,0,.18)); }
  .doc table { border-collapse:separate; border-spacing:0; width:100%; font-size:.92em; line-height:1.45; font-variant-numeric:tabular-nums; }
  .doc th { position:sticky; top:0; z-index:2; background:var(--surface); text-align:left; font-weight:600; color:var(--encre); padding:.7em 1em; border-bottom:1px solid var(--bord); vertical-align:bottom; }
  .doc td { padding:.68em 1em; border-bottom:1px solid var(--bord); vertical-align:top; min-width:6.5em; }
  .doc tr:last-child td { border-bottom:0; }
  .doc td:first-child, .doc th:first-child { min-width:6em; }
  .doc td:first-child { color:var(--encre); font-weight:500; }
  .doc .glisse td:first-child, .doc .glisse th:first-child { position:sticky; left:0; background:var(--fond); z-index:1; box-shadow:1px 0 0 var(--bord); }
  .doc .glisse th:first-child { background:var(--surface); z-index:3; }
  .doc .glisse td { min-width:8.5em; }
  .doc td.d-num, .doc th.d-num { text-align:right; white-space:nowrap; min-width:4em; }
  .doc td .oui { color:var(--ok); font-weight:600; } .doc td .non { color:var(--tres-doux); }
  /* code */
  .doc .d-code { background:var(--surface); border-radius:12px; margin:1.1em 0 1.5em; overflow:hidden; }
  .doc .d-code > div { display:flex; align-items:center; justify-content:space-between; padding:.45em .5em .1em 1.15em; font-size:.78em; color:var(--tres-doux); min-height:2.2em; }
  .d-copie { all:unset; box-sizing:border-box; cursor:pointer; font:500 12px/1 var(--corps); color:var(--doux); padding:7px 10px; border-radius:7px; }
  .d-copie:hover { background:var(--verre2); color:var(--encre); }
  .doc pre { margin:0; padding:.5em 1.15em 1.1em; overflow-x:auto; font:.86em/1.6 var(--mono); color:var(--encre); tab-size:2; scrollbar-width:thin; }
  .doc pre code { all:unset; font:inherit; }
  .doc .k { color:#c4a7ff; } .doc .s { color:#9fd6a3; } .doc .c { color:#8b8b96; } .doc .m { color:#f0b27a; } .doc .f { color:#8fc7ff; }
  html.clair .doc .k { color:#6b3fc9; } html.clair .doc .s { color:#1c7a3a; } html.clair .doc .c { color:#6d6d78; } html.clair .doc .m { color:#a04c00; } html.clair .doc .f { color:#0b62ad; }
  /* sommaire : replié en haut, à gauche en grand */
  .doc .d-som { margin:0 0 1.7em; border-block:1px solid var(--bord); }
  .doc h1 + .d-som { margin-top:1.1em; }
  .doc .d-som summary { cursor:pointer; list-style:none; padding:.62em 0; font-size:.9em; color:var(--doux); display:flex; align-items:center; justify-content:space-between; }
  .doc .d-som summary::-webkit-details-marker { display:none; }
  .doc .d-som summary::after { content:""; width:.42em; height:.42em; border:solid currentColor; border-width:0 1.5px 1.5px 0; transform:rotate(45deg) translate(-.1em,-.1em); margin-right:.3em; transition:transform .15s; }
  .doc .d-som[open] summary::after { transform:rotate(-135deg) translate(-.1em,-.1em); }
  .doc .d-som summary:hover { color:var(--encre); }
  .doc .d-som a, .doc .d-cote a { display:block; color:var(--doux); text-decoration:none; font-size:.92em; line-height:1.4; padding:.32em 0; cursor:pointer; }
  .doc .d-som a:hover, .doc .d-cote a:hover { color:var(--encre); }
  .doc .d-som nav { padding:0 0 .7em; }
  .doc .d-cote { display:none; }
  .doc .d-ecrit { height:1.6em; display:flex; align-items:center; gap:5px; }
  .doc .d-ecrit i { width:5px; height:5px; border-radius:50%; background:var(--doux); animation:respire 1.2s ease-in-out infinite; } .doc .d-ecrit i:nth-child(2) { animation-delay:.15s; } .doc .d-ecrit i:nth-child(3) { animation-delay:.3s; }
  .doc .d-ecrit[hidden], .doc .d-fin[hidden] { display:none; }
  .doc .d-fin { font-size:.86em; color:var(--doux); margin-top:1.6em; }
  @media (max-width:480px) {
    .doc { font-size:calc(15px * var(--z)); padding-top:6px; }
    .doc h1 { font-size:1.72em; } .doc h2 { font-size:1.26em; margin-top:1.75em; }
    .doc dl.d-dl > div { grid-template-columns:1fr; }
    .doc .d-temps.long > div { grid-template-columns:minmax(3.2em, max-content) 1px 1fr; } .doc .d-temps.long time { max-width:6.2em; }
    .doc th, .doc td { padding:.6em .8em; } .doc .glisse td { min-width:7.4em; } .doc .glisse td:first-child { min-width:6.4em; max-width:7.6em; }
  }
  @media (min-width:1080px) {
    .doc { font-size:calc(17px * var(--z)); padding-top:36px; }
    .doc .d-large { margin-inline:-3.2em; }
  }
  @media (min-width:1260px) {
    .doc.avec-som { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,42.5em) minmax(0,1fr); }
    .doc.avec-som .corps-doc { grid-column:2; margin:0; width:100%; }
    .doc.avec-som .d-som { display:none; }
    .doc.avec-som .d-cote { display:block; grid-column:1; grid-row:1; position:sticky; top:36px; align-self:start; padding:.4em 3em 0 0; max-width:19em; justify-self:end; width:100%; font-size:.86em; max-height:calc(100vh - 110px); overflow-y:auto; scrollbar-width:none; }
    .doc .d-cote a { padding:.4em 0; } .doc .d-cote a.ici { color:var(--encre); font-weight:600; }
  }
  /* petite carte de réponse */
  .carte-rep { padding:4px 18px 16px 20px; font-size:calc(15px * var(--z)); }
  .carte-rep .q { font-size:.88em; line-height:1.4; color:var(--doux); margin:0 0 .5em; text-wrap:pretty; }
  .carte-rep .cle { font:600 2.1em/1.12 var(--titre); letter-spacing:-.025em; color:var(--encre); margin:0 0 .28em; font-variant-numeric:tabular-nums; text-wrap:balance; }
  .carte-rep .cle.moyen { font-size:1.55em; }
  .carte-rep .t { line-height:1.55; color:var(--texte); margin:0; text-wrap:pretty; }
  .carte-rep .t + .t { margin-top:.6em; }
  .carte-rep .t.gros { font-size:1.14em; line-height:1.45; color:var(--encre); }
  .carte-rep .t b { font-weight:600; color:var(--encre); }
  #passage .carte-rep { padding:0; }
  /* impression et PDF */
  @media print {
    @page { size:A4; margin:18mm 17mm 18mm; }
    html, body { height:auto !important; background:#fff !important; } body { overflow:visible !important; }
    :root:root, html.clair:root { --fond:#fff; --surface:#f4f4f5; --leve:#fff; --encre:#17171a; --texte:#2b2b31; --doux:#5f5f6a; --tres-doux:#6f6f7a; --bord:#dddde2; --accent:#5b4bd6; --verre2:#ececef; --ok:#0f8a58; --z:1 !important; color-scheme:light !important; }
    #cadre { display:block !important; height:auto !important; border:0 !important; } header, #menu, #toast, #neuf, #passage, .prise, #studio, #visio, .d-som, .d-cote, .d-copie, .d-ecrit { display:none !important; }
    #defile { overflow:visible !important; margin:0 !important; } .app { max-width:none !important; padding:0 !important; }
    .doc { display:block !important; padding:0 !important; font-size:11pt !important; } .doc .corps-doc { max-width:none; }
    .doc .d-tab { max-height:none; overflow:visible; -webkit-mask-image:none; mask-image:none; } .doc .d-large { margin-inline:0; } .doc th { position:static; } .doc td, .doc th { min-width:0 !important; }
    .doc h1, .doc h2, .doc h3 { break-after:avoid; } .doc tr, .doc .d-note, .doc li, .doc .d-gens > div, .doc .d-temps > div, .doc blockquote, .doc .d-duo > div { break-inside:avoid; }
    .doc pre { white-space:pre-wrap; } * { -webkit-print-color-adjust:exact; print-color-adjust:exact; } .b.nait, .entree { animation:none !important; }
  }`;
  if (!document.getElementById("d-css")) {
    const st = document.createElement("style"); st.id = "d-css"; st.textContent = css; document.head.appendChild(st);
  }

  /* ------------------------------------------------------------------ texte courant : gras, italique, code, liens */
  const fr = t => String(t ?? "").replace(/(https?:\/\/\S+)|([\wÀ-ÿœŒ])'(?=[\wÀ-ÿœŒ«*])/g, (tout, url, a) => url || `${a}’`);       // l'apostrophe des livres
  function ligne(t, vivant) {
    let s = String(t || "").replace(/<br\s*\/?>/gi, "\n");
    if (vivant) {                                         // marques pas encore fermées : jamais montrées telles quelles
      s = s.replace(/!?\[[^\]]*$|!?\[[^\]]*\]\([^)]*$/, m => m.replace(/^!?\[/, "").replace(/\]\(.*$/, ""));
      if ((s.match(/\*\*/g) || []).length % 2) { s = s.replace(/\*{1,2}$/, ""); if ((s.match(/\*\*/g) || []).length % 2) s += "**"; }
      if ((s.match(/`/g) || []).length % 2) s += "`";
      s = s.replace(/(^|[\s(])\*$/, "$1").replace(/\*\*\*\*/g, "");
    }
    const codes = [];
    s = s.replace(/`([^`]+)`/g, (_, c) => `\u0001${codes.push(c) - 1}\u0002`);
    s = e(fr(s));
    s = s.replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1");
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, x, u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${x}</a>`);
    s = s.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:])/g, (_, a, u) => `${a}<a href="${u}" target="_blank" rel="noopener noreferrer">${u.replace(/^https?:\/\/(?:www\.)?/, "").slice(0, 46)}</a>`);
    s = s.replace(/\*\*\*(.+?)\*\*\*/g, "<strong><em>$1</em></strong>").replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/(^|[^\w_])__(.+?)__(?!\w)/g, "$1<strong>$2</strong>");
    s = s.replace(/(^|[^\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])/g, "$1<em>$2</em>").replace(/(^|[^\w_])_(?!\s)([^_\n]+?)_(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/~~(.+?)~~/g, "<s>$1</s>");
    s = s.replace(/ ([!?:;»%€])/g, "\u00a0$1").replace(/« /g, "«\u00a0").replace(/(\d) (?=\d{3}\b)/g, "$1\u202f");       // espaces françaises : jamais de « ? » seul à la ligne
    s = s.replace(/(^|[\s(«'’>–;-])([IVX]{1,6}(?=e(?:rs?|s)?(?![\wÀ-ÿ]))|I(?=res?(?![\wÀ-ÿ]))|\d{1,4})(ers?|[èe]?res?|èmes?|nde?|es?)(?![\wÀ-ÿ]|-\d|[^<]*>)/g,
      (tout, a, n, r) => /^[VX]/.test(n) && r.startsWith("er") ? tout : `${a}${n}<sup>${r}</sup>`);      // XXe siècle, 1er janvier, Napoléon Ier (jamais « Vers »)
    s = s.replace(/\u0001(\d+)\u0002/g, (_, i) => `<code>${e(codes[+i])}</code>`);
    return s.replace(/\n/g, "<br>");
  }
  const nu = t => String(t || "").replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/[*_`#]+/g, "").trim();
  window.marquer = (t, cle) => {
    let h = ligne(t);
    if (cle && !/<strong>/.test(h)) { const k = [ligne(cle), e(fr(cle))].find(x => h.includes(x)) || "", i = k ? h.indexOf(k) : -1; if (i >= 0) h = h.slice(0, i) + `<b>${k}</b>` + h.slice(i + k.length); }
    return h.replace(/<(\/?)strong>/g, "<$1b>");
  };

  /* ------------------------------------------------------------------ blocs */
  const PUCE = /^(\s*)([-*•+]|\d{1,3}[.)])\s+(.*)$/, TITRE = /^\s*(#{1,6})\s*(\S.*?)\s*#*\s*$/;
  const DEBUT = /^\s*(?:#{1,6}\s*\S|```|>|\||[-*•+]\s+|\d{1,3}[.)]\s+)/;
  function blocs(md, vivant) {
    const L = String(md || "").replace(/\r/g, "").split("\n"), out = [];
    if (vivant && /^\s*(?:[#>|*•+\-`]+|\d{1,3}[.)]?)\s*$/.test(L[L.length - 1])) L.pop();        // marque en cours d'écriture
    let i = 0;
    while (i < L.length) {
      const x = L[i], s = x.trim();
      if (!s) { i++; continue; }
      if (s.startsWith("```")) {
        let j = i + 1; const c = [];
        while (j < L.length && !L[j].trim().startsWith("```")) c.push(L[j++]);
        out.push({ t:"code", lang:s.slice(3).trim(), texte:c.join("\n") }); i = j + 1; continue;
      }
      let m = TITRE.exec(x);
      if (m) { out.push({ t:"h", n:Math.min(4, m[1].length), texte:m[2] }); i++; continue; }
      if (/^\*\*[^*]{2,80}\*\*\s*:?$/.test(s) && !(vivant && i === L.length - 1)) { out.push({ t:"h", n:3, texte:s.replace(/\*\*|:\s*$/g, "").trim() }); i++; continue; }
      if (/^(?:[-*_]\s*){3,}$/.test(s)) { i++; continue; }
      if (s.startsWith("|")) {
        const r = [];
        let j = i;
        while (j < L.length && L[j].trim().startsWith("|")) r.push(L[j++].trim());
        const sep = r.length > 1 && /^\|?[\s:|-]*-[\s:|-]*\|?$/.test(r[1]);
        if (sep || r.length > 2) {
          if (vivant && j === L.length && !/\|$/.test(r[r.length - 1])) r.pop();          // ligne à moitié écrite
          const cel = l => l.replace(/^\|/, "").replace(/\|$/, "").split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|"));
          const tete = cel(r[0]), lignes = r.slice(sep ? 2 : 1).map(cel).map(c => [...c, ...Array(tete.length).fill("")].slice(0, tete.length));
          out.push({ t:"table", tete, lignes });
        } else if (!(vivant && j === L.length)) out.push({ t:"p", texte:r.map(l => l.replace(/^\||\|$/g, "").trim()).join("\n") });
        i = j; continue;
      }
      if (s.startsWith(">")) {
        const q = [];
        while (i < L.length && L[i].trim().startsWith(">")) {
          const y = L[i].trim().replace(/^>+\s?/, "");
          if (q.length && NOTES.some(([r]) => r.test(y))) break;                 // « > À retenir » puis « > Astuce » : deux encadrés
          q.push(y); i++;
        }
        out.push({ t:"quote", texte:q.join("\n").trim() }); continue;
      }
      m = PUCE.exec(x);
      if (m) {
        const ordre = /\d/.test(m[2]), items = [], base = m[1].length, debut = ordre ? parseInt(m[2]) : 1;
        while (i < L.length) {
          const y = L[i], k = PUCE.exec(y);
          if (k && (k[1].length >= base + 2 || /\d/.test(k[2]) === ordre)) {
            const c = /^\[([ xX])\]\s*(.*)$/.exec(k[3]), it = { texte: c ? c[2] : k[3], coche: c ? c[1] !== " " : null, sous: [] };
            if (k[1].length >= base + 2 && items.length) items[items.length - 1].sous.push(it.texte); else items.push(it);
          } else if (k && !ordre && items.length && /\d/.test(k[2])) break;
          else if (k && ordre && items.length) items[items.length - 1].sous.push(k[3]);      // « 1. … » puis « - détail » sans retrait
          else if (y.trim() && items.length && /^\s{2,}/.test(y) && !DEBUT.test(y)) items[items.length - 1].texte += " " + y.trim();
          else if (!y.trim() && i + 1 < L.length && PUCE.test(L[i + 1]) && /\d/.test(PUCE.exec(L[i + 1])[2]) === ordre) {}
          else break;
          i++;
        }
        out.push({ t: ordre ? "ol" : "ul", items, debut }); continue;
      }
      const p = [s]; i++;
      while (i < L.length && L[i].trim() && !DEBUT.test(L[i]) && !(p[p.length - 1].length > 110 && /[.!?…»]$/.test(p[p.length - 1]))) p.push(L[i++].trim());
      out.push({ t:"p", texte:p.join("\n") });
    }
    return out;
  }

  /* ------------------------------------------------------------------ du sens à la forme (sans rien inventer) */
  const MOIS = "janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre";
  const DATE = new RegExp(`^\\*{0,2}((?:(?:vers|en|fin|début|été|hiver|automne|printemps|le|avant|après|depuis|années?|an)\\s+)*(?:(?:\\d{1,2}(?:er)?\\s+)?(?:${MOIS})(?:\\s+\\d{3,4})?|\\d{3,4}(?:\\s*[-–—àa]\\s*\\d{2,4})?(?:\\s+(?:av|ap)\\.?\\s*J\\.?-?C\\.?)?|[IVX]+e\\s+siècle|\\d{1,2}\\s?h(?:\\s?\\d{2})?|(?:jour|semaine|étape|mois)\\s+\\d+(?:\\s*[-–à]\\s*\\d+)?))\\*{0,2}\\s*(?:[:–—-]|\\*{2}\\s*[:–—-]?)\\s*\\*{0,2}\\s*(.+)$`, "i");
  const TERME = /^\*\*([^*]{1,70}?)\s*:?\s*\*\*\s*(?:[:–—-]\s*|(?=\())?(.*)$/s;
  const CHIFFRE = /^[~≈+−-]?\d[\d\s.,]*\s*(?:%|€|\$|[a-zA-Zµ°²³/]{1,14}(?:\s(?:de\s)?[a-zé]{1,12})?)?$/;
  const NOTES = [[/^(?:\*\*)?(à retenir|en bref|en résumé|l'essentiel|le verdict|verdict|conclusion|bon à savoir|note|le saviez-vous)\s*(?:\*\*)?\s*[:.–—-]\s*(?:\*\*)?\s*/i, ""],
                 [/^(?:\*\*)?(astuce|conseil|mon conseil|idée|coup de cœur)\s*(?:\*\*)?\s*[:.–—-]\s*(?:\*\*)?\s*/i, "astuce"],
                 [/^(?:\*\*)?(attention|important|avertissement|prudence|danger)\s*(?:\*\*)?\s*[:!.–—-]\s*(?:\*\*)?\s*/i, "attention"]];
  const initiales = n => { let m = nu(n).replace(/\(.*?\)/g, "").replace(/[«»"]/g, "").replace(/(^|\s)[ld]['’]/gi, "$1").split(/[\s-]+/).filter(x => x && !/^(?:de|du|des|la|le|les|et|the|of|von|van)$/i.test(x)); const g = m.filter(x => /^[A-ZÀ-Ý]/.test(x)); if (g.length) m = g; return ((m[0] || "?")[0] + (m.length > 1 ? m[m.length - 1][0] : "")).toUpperCase(); };

  function codeColore(t, lang) {
    const l = plat(lang).split(/\s/)[0];
    const com = /^(?:py|python|bash|sh|shell|powershell|ps1|yaml|yml|ruby|rb|r|toml|dockerfile|nginx)?$/.test(l) ? "#[^\\n]*" : /^(?:sql|lua)$/.test(l) ? "--[^\\n]*" : /^(?:html|xml|svg)$/.test(l) ? "<!--[\\s\\S]*?-->" : "\\/\\/[^\\n]*|\\/\\*[\\s\\S]*?\\*\\/";
    const cles = "def|class|return|import|from|as|if|elif|else|for|while|in|not|and|or|is|try|except|finally|with|lambda|yield|pass|break|continue|raise|global|async|await|None|True|False|const|let|var|function|new|this|typeof|switch|case|default|throw|catch|export|extends|true|false|null|undefined|public|private|static|void|int|string|bool|float|do|then|fi|done|esac|echo|sudo|cd|SELECT|FROM|WHERE|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|TABLE|JOIN|LEFT|INNER|ON|GROUP|ORDER|BY|LIMIT|AND|OR|NOT|NULL|param|foreach";
    const re = new RegExp(`(${com})|("""[\\s\\S]*?"""|'''[\\s\\S]*?'''|"(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*'|\`(?:\\\\.|[^\`\\\\])*\`)|\\b(${cles})\\b|\\b(\\d+(?:\\.\\d+)?)\\b|([A-Za-zÀ-ÿ_][\\wÀ-ÿ-]*)(?=\\()`, "g");
    let out = "", p = 0, m;
    if (t.length > 30000 || /^(?:text|texte|txt|plain|console|output)$/.test(l)) return e(t);
    while ((m = re.exec(t))) {
      out += e(t.slice(p, m.index)); p = m.index + m[0].length;
      const c = m[1] !== undefined ? "c" : m[2] !== undefined ? "s" : m[3] !== undefined ? "k" : m[4] !== undefined ? "m" : "f";
      out += `<span class="${c}">${e(m[0])}</span>`;
      if (!m[0]) re.lastIndex++;
    }
    return out + e(t.slice(p));
  }

  function table(b, viv) {
    const n = b.tete.length;
    const num = b.tete.map((_, c) => c > 0 && b.lignes.length > 0 && b.lignes.every(l => !nu(l[c]) || /^[-–—]$/.test(nu(l[c])) || CHIFFRE.test(nu(l[c]))) && b.lignes.some(l => /\d/.test(l[c])));
    const cel = (t, c) => { const x = plat(nu(t)); return /^(?:✓|✔|✅|oui)$/.test(x) ? `<span class="oui">${x === "oui" ? "Oui" : "✓"}</span>` : /^(?:✗|✘|❌|x|non)$/.test(x) ? `<span class="non">${x === "non" ? "Non" : "–"}</span>` : ligne(t, viv); };
    return `<div class="d-tab${n > 3 ? " glisse" : ""}${n > 4 ? " d-large" : ""}"><table><thead><tr>${b.tete.map((t, c) => `<th${num[c] ? ' class="d-num"' : ""}>${ligne(t, viv)}</th>`).join("")}</tr></thead>
      <tbody>${b.lignes.map(l => `<tr>${l.map((t, c) => `<td${num[c] ? ' class="d-num"' : ""}>${cel(t, c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  const POUR = /^(?:les )?(?:avantages|points? forts?|pour|atouts|forces|les plus|bienfaits)\b/, CONTRE = /^(?:les )?(?:inconvenients|points? faibles?|contre|limites|faiblesses|les moins|risques|defauts)\b/;

  /* md → [{html, id?, titre?}] : un élément par bloc de la page */
  function composer(d, vivant) {
    const B = blocs(d.md, vivant), out = [], coches = new Set(d.coches || []);
    let h = "", titre = "", som = [], nEt = 0, nCase = 0, premier = true;
    for (let k = 0; k < B.length; k++) {
      const b = B[k], der = vivant && k === B.length - 1;
      if (b.t === "h") {
        const t = nu(b.texte).replace(/\s*:$/, "");
        if (b.n === 1 && !titre) { titre = t; out.push({ cle:"titre", html:`<h1>${ligne(b.texte.replace(/\*\*/g, ""), der)}</h1>` }); continue; }
        premier = false; h = plat(t);
        const a = B[k + 1], c = B[k + 2], g = B[k + 3];
        if (POUR.test(h) && a && a.t === "ul" && c && c.t === "h" && CONTRE.test(plat(nu(c.texte))) && g && g.t === "ul") {
          const col = (x, y, cl) => `<div class="${cl}"><h3>${ligne(x.texte.replace(/\*\*/g, ""))}</h3><ul>${y.items.map(i => `<li>${ligne(i.texte, der)}</li>`).join("")}</ul></div>`;
          out.push({ html:`<div class="d-duo">${col(b, a, "plus")}${col(c, g, "moins")}</div>` }); k += 3; continue;
        }
        const n = Math.max(2, Math.min(4, b.n)), id = n === 2 ? `s${som.length}` : "";
        if (id) som.push({ id, t });
        out.push({ id, html:`<h${n}>${ligne(b.texte.replace(/\*\*/g, "").replace(/\s*:$/, ""), der)}</h${n}>` }); continue;
      }
      if (b.t === "p") {
        const it = /^([*_])([^*_].*?)\1?$/s.exec(b.texte);
        if (premier && titre && k <= 1 && it && (b.texte.endsWith(it[1]) || der) && b.texte.length < 260) { out.push({ html:`<p class="d-sous">${ligne(it[2], der)}</p>` }); premier = false; continue; }
        const nt = NOTES.slice(0, 3).find(([r]) => r.test(b.texte) && /^\*\*/.test(b.texte));
        if (nt) { const m = nt[0].exec(b.texte); out.push({ html:note(m[1], b.texte.slice(m[0].length), nt[1], der) }); continue; }
        out.push({ html:`<p>${ligne(b.texte, der)}</p>` }); premier = false; continue;
      }
      if (b.t === "quote") {
        const nt = NOTES.find(([r]) => r.test(b.texte));
        if (nt) { const m = nt[0].exec(b.texte); out.push({ html:note(m[1], b.texte.slice(m[0].length), nt[1], der) }); continue; }
        if (der && /^(?:\*\*)?(?:à|en|l'|le |ast|con|att|imp|ver|bon|mon|not)[^:]{0,16}$/i.test(b.texte)) continue;       // « > À rete… » : son étiquette arrive
        const lg = b.texte.split("\n"), f = lg.length > 1 && /^[—–-]\s*/.test(lg[lg.length - 1]) ? lg.pop().replace(/^[—–-]\s*/, "") : "";
        const texte = lg.join("\n").trim(), cite = /^[«"“]/.test(texte) || f;
        out.push({ html: cite ? `<blockquote><p>${ligne(texte.replace(/^[«"“]\s*/, "").replace(/\s*[»"”]$/, ""), der)}</p>${f ? `<footer>${ligne(f, der)}</footer>` : ""}</blockquote>` : `<div class="d-note"><p>${ligne(texte, der)}</p></div>` });
        continue;
      }
      if (b.t === "code") { out.push({ html:`<div class="d-code"><div><span>${e(b.lang)}</span><button class="d-copie" data-copie>Copier</button></div><pre><code>${codeColore(b.texte, b.lang)}</code></pre></div>` }); continue; }
      if (b.t === "table") { if (b.lignes.length || !der) out.push({ html:table(b, der) }); continue; }
      const I = b.items, sous = x => x.sous.length ? `<ul>${x.sous.map(s => `<li>${ligne(s, der)}</li>`).join("")}</ul>` : "";
      if (b.t === "ul" && I.some(x => x.coche !== null)) {
        out.push({ html:`<div class="d-cases">${I.map(x => { const c = `c${nCase++}`, f = coches.has(c) || (x.coche && !coches.has("-" + c)); return `<div class="d-case${f ? " fait" : ""}" data-coche="${c}" role="checkbox" aria-checked="${!!f}" tabindex="0"><i></i><span>${ligne(x.texte, der)}${sous(x)}</span></div>`; }).join("")}</div>` }); continue;
      }
      const M = I.map(x => DATE.exec(x.texte));
      if (M.length && M.every((m, i) => m || (der && i === M.length - 1)) && (M.length >= 3 || (der && M[0]))) {
        const long = M.some(m => m && m[1].length > 9);
        out.push({ html:`<div class="d-temps${long ? " long" : ""}">${I.map((x, i) => M[i] ? `<div><time>${e(M[i][1].replace(/^(?:en|le)\s+/i, ""))}</time><u></u><p>${ligne(maj(M[i][2].replace(/^\*\*\s*/, "")), der && i === I.length - 1)}${sous(x)}</p></div>` : "").join("")}</div>` }); continue;
      }
      if (b.t === "ul") {
        const D = I.map(x => TERME.exec(x.texte)), tous = D.every((m, i) => (m && (m[2].trim() || der)) || (der && i === D.length - 1));
        const cl = D.filter(Boolean);
        if (tous && cl.length >= 2 && cl.every(m => CHIFFRE.test(m[1].trim()) && m[2].length < 90) && !der) {
          out.push({ html:`<div class="d-chiffres">${D.map(m => `<div><b>${ligne(m[1])}</b><span>${ligne(m[2])}</span></div>`).join("")}</div>` }); continue;
        }
        const gens = /personnage|protagoniste|heros|qui est qui|acteurs|equipe|figures/.test(h);
        if (tous && (cl.length >= 3 || (cl.length === 2 && gens) || (der && cl.length))) {
          const vues = D.map((m, i) => [m, i]).filter(([m]) => m);
          if (gens) out.push({ html:`<div class="d-gens">${vues.map(([m, i]) => `<div><i style="background:color-mix(in srgb, var(--p${i % 7}) 16%, transparent);color:var(--p${i % 7})">${e(initiales(m[1]))}</i><div><b>${ligne(m[1])}</b><span>${ligne(maj(m[2]), der && i === D.length - 1)}${sous(I[i])}</span></div></div>`).join("")}</div>` });
          else out.push({ html:`<dl class="d-dl">${vues.map(([m, i]) => `<div><dt>${ligne(m[1])}</dt><dd>${ligne(maj(m[2]), der && i === D.length - 1)}${sous(I[i])}</dd></div>`).join("")}</dl>` });
          continue;
        }
        out.push({ html:`<ul class="d-ul">${I.map((x, i) => `<li>${ligne(x.texte, der && i === I.length - 1)}${sous(x)}</li>`).join("")}</ul>` }); continue;
      }
      out.push({ html:`<ol class="d-ol">${I.map((x, i) => { const c = `e${nEt++}`, f = coches.has(c); return `<li class="${f ? "fait" : ""}"><button class="n" data-coche="${c}" title="Cocher" aria-pressed="${f}">${f ? "✓" : b.debut + i}</button><div class="t">${ligne(x.texte, der && i === I.length - 1)}${sous(x)}</div></li>`; }).join("")}</ol>` });
    }
    return { blocs:out, titre, som };
  }
  const maj = t => t.charAt(0).toUpperCase() + t.slice(1);
  const note = (q, t, cl, viv) => `<div class="d-note ${cl}"><b class="q">${e(fr(maj(q)))}</b>${t.split(/\n/).filter(x => x.trim()).map(p => `<p>${ligne(maj(p), viv)}</p>`).join("")}</div>`;

  const TYPES = { resume:"Résumé", comparaison:"Comparaison", chronologie:"Chronologie", recit:"Histoire", biographie:"Biographie", tutoriel:"Tutoriel", programme:"Programme", plan:"Plan", texte:"Texte",
                  idees:"Idées", methode:"Méthode", liste:"Liste", explication:"Explication", traduction:"Traduction" };

  const quand = it => {                                 // d'aujourd'hui : l'heure ; plus ancien : le jour aussi
    if (!it.t || new Date(it.t * 1000).toDateString() === new Date().toDateString()) return it.heure;
    return new Date(it.t * 1000).toLocaleDateString("fr-FR", { day:"numeric", month:"long" }) + (it.heure ? ` à ${it.heure}` : "");
  };

  /* ------------------------------------------------------------------ afficher et mettre à jour sur place */
  const S = { ident:"", suit:true, auto:false, fini:true, cible:null };
  const DEFILE = () => document.getElementById("defile");
  function squelette(vue) {
    vue.className = "";
    vue.innerHTML = `<article class="doc"><nav class="d-cote" aria-label="Sommaire"></nav><div class="corps-doc"><div class="d-meta"></div><div class="d-blocs"></div><div class="d-ecrit" hidden><i></i><i></i><i></i></div><p class="d-fin" hidden></p></div></article>`;
  }
  window.majDocument = function (item, vue, meme) {
    const d = item.donnees || {}, vivant = !!d.vivant, D = DEFILE();
    if (!meme || !vue.querySelector(".doc")) {
      squelette(vue);
      Object.assign(S, { ident:item.ident, suit:vivant, fini:!vivant, cible:null, neuf:true });
    }
    const etait = !S.fini, c = composer(d, vivant), hote = vue.querySelector(".d-blocs"), doc = vue.querySelector(".doc");
    if (!c.titre) c.blocs.unshift({ cle:"titre", html:`<h1>${e(fr(item.titre))}</h1>` });
    let change = null;
    c.blocs.forEach((b, i) => {
      let el = hote.children[i];
      if (!el) { el = document.createElement("div"); el.className = vivant || !S.neuf ? "b nait" : "b"; hote.appendChild(el); }
      if (el._h !== b.html) { el._h = b.html; el.innerHTML = b.html; change = el; }
      if (b.id) el.id = b.id; else el.removeAttribute("id");
    });
    while (hote.children.length > c.blocs.length) hote.lastChild.remove();
    // en-tête, sommaire
    const mots = nu(d.md).split(/\s+/).length, min = Math.max(1, Math.round(mots / 220));
    const meta = [TYPES[d.type] || "", vivant ? "en cours d'écriture" : `${min} min de lecture`, quand(item), d.version > 1 ? `version ${d.version}` : ""].filter(Boolean).join(" · ");
    vue.querySelector(".d-meta").textContent = meta;
    const long = c.som.length >= 4 && !vivant;
    doc.classList.toggle("avec-som", c.som.length >= 3 && (!vivant || innerWidth >= 1260));
    let som = vue.querySelector(".d-som");
    const liens = c.som.map(s => `<a data-va="${s.id}">${e(fr(s.t))}</a>`).join("");
    vue.querySelector(".d-cote").innerHTML = liens;
    if (long && !window.IMPRESSION) {
      if (!som) { som = document.createElement("details"); som.className = "d-som"; }
      som.innerHTML = `<summary>${c.som.length} parties</summary><nav>${liens}</nav>`;
      const av = hote.querySelector(".d-sous") || hote.querySelector("h1");       // dans le bloc du titre : l'ordre des blocs ne bouge pas
      if (av) av.parentNode.appendChild(som);
    } else if (som) som.remove();
    vue.querySelector(".d-ecrit").hidden = !vivant;
    const fin = vue.querySelector(".d-fin"); fin.hidden = !d.note; fin.textContent = d.note || "";
    brancher(item, vue, doc);
    vue.querySelectorAll(".d-tab").forEach(t => { const f = () => t.classList.toggle("suite", t.scrollWidth - t.clientWidth - t.scrollLeft > 6); t.onscroll = f; f(); });
    if (change && vivant && !S.neuf) S.cible = change;
    if (vivant && (d.modif === "ajouter" || d.modif === "passage") && S.neuf) { S.cible = change; }
    if (vivant) suivre();
    if (!vivant && etait) {                            // fini d'écrire : retour en haut s'il n'a pas touché à la page
      S.fini = true; S.cible = null;
      cancelAnimationFrame(boucle); boucle = 0;
      if (S.suit && !d.modif && D.scrollTop > 40) glisse(0, 520);
    }
    S.neuf = false;
    reperer();
  };
  function brancher(item, vue, doc) {
    vue.querySelectorAll("[data-va]").forEach(a => a.onclick = () => { const c = document.getElementById(a.dataset.va); if (c) { S.suit = false; glisse(c.getBoundingClientRect().top - DEFILE().getBoundingClientRect().top + DEFILE().scrollTop - 10, 380); } });
    vue.querySelectorAll("[data-copie]").forEach(b => b.onclick = async () => {
      const t = b.closest(".d-code").querySelector("code").textContent, r = await act("copier", { texte:t });
      if (!(r && r.ok)) { try { await navigator.clipboard.writeText(t); } catch (x) { return; } }
      b.textContent = "Copié"; setTimeout(() => b.textContent = "Copier", 1600);
    });
    vue.querySelectorAll("[data-coche]").forEach(b => {
      const f = () => {
        const li = b.closest("li,.d-case"), oui = !li.classList.contains("fait"), c = b.dataset.coche;
        li.classList.toggle("fait", oui);
        if (b.classList.contains("n")) { b.dataset.n = b.dataset.n || (b.textContent === "✓" ? String([...li.parentNode.children].indexOf(li) + 1) : b.textContent); b.textContent = oui ? "✓" : b.dataset.n; b.setAttribute("aria-pressed", oui); }
        else b.setAttribute("aria-checked", oui);
        const s = new Set((item.donnees || {}).coches || []); s[oui ? "add" : "delete"](c); s[oui ? "delete" : "add"]("-" + c);
        item.donnees.coches = [...s];
        act("cocher", { ident:item.ident, cle:c, oui }); act("cocher", { ident:item.ident, cle:"-" + c, oui:!oui });
      };
      b.onclick = f;
      if (!b.classList.contains("n")) b.onkeydown = k => { if (k.key === " " || k.key === "Enter") { k.preventDefault(); f(); } };
    });
  }

  /* défilement : suit l'écriture, sauf si JB est remonté ; il revient en bas, ça suit de nouveau */
  let glis = 0;
  function glisse(y, ms) {
    const D = DEFILE(), y0 = D.scrollTop, t0 = performance.now();
    cancelAnimationFrame(glis); S.auto = true;
    const pas = t => { const p = Math.min(1, (t - t0) / ms), q = 1 - Math.pow(1 - p, 3); D.scrollTop = y0 + (y - y0) * q; if (p < 1) glis = requestAnimationFrame(pas); else setTimeout(() => S.auto = false, 60); };
    glis = requestAnimationFrame(pas);
  }
  let boucle = 0;
  function suivre() {
    if (!S.suit || boucle) return;
    const D = DEFILE();
    const pas = () => {
      boucle = 0;
      if (!S.suit || !S.cible || !S.cible.isConnected) return;
      const bas = S.cible.getBoundingClientRect().bottom - D.getBoundingClientRect().top - D.clientHeight + 46;     // le dernier bloc écrit reste visible
      if (bas > 1) { S.auto = true; D.scrollTop += Math.max(1, Math.min(60, bas * .16)); boucle = requestAnimationFrame(pas); } else S.auto = false;
    };
    boucle = requestAnimationFrame(pas);
  }
  window.suivreEcriture = oui => { S.suit = oui; if (!oui) { cancelAnimationFrame(boucle); boucle = 0; S.auto = false; } };
  function brancherDefile() {
    const D = DEFILE();
    if (!D) return;
    D.addEventListener("wheel", ev => { if (ev.deltaY < 0) { S.suit = false; cancelAnimationFrame(glis); } }, { passive:true });
    D.addEventListener("pointerdown", ev => { if (ev.target === D) S.suit = false; });
    addEventListener("keydown", ev => { if (["PageUp", "ArrowUp", "Home"].includes(ev.key)) S.suit = false; });
    let av = 0;
    D.addEventListener("scroll", () => {
      if (!S.auto && D.scrollTop < av - 4) S.suit = false;
      if (!S.fini && D.scrollHeight - D.scrollTop - D.clientHeight < 60) S.suit = true;
      av = D.scrollTop; reperer();
    }, { passive:true });
  }
  function reperer() {                                 // la partie lue, dans le sommaire de gauche
    const D = DEFILE(), L = document.querySelectorAll(".d-cote a");
    if (!D || !L.length) return;
    const haut = D.getBoundingClientRect().top + 120;
    let ici = null;
    L.forEach(a => { const c = document.getElementById(a.dataset.va); if (c && c.getBoundingClientRect().top <= haut) ici = a; });
    L.forEach(a => a.classList.toggle("ici", a === ici));
  }
  brancherDefile();
  addEventListener("resize", () => document.querySelectorAll(".d-tab").forEach(t => t.onscroll && t.onscroll()));

  R.document = (item, el) => window.majDocument(item, el, false);

  /* ------------------------------------------------------------------ petite carte de réponse */
  R.reponse = function (item, el) {
    const d = item.donnees || {}, t = String(d.texte || "").trim(), cle = String(d.cle || "").trim();
    const seule = cle && nu(t).replace(/[\s.!]+/g, "") === cle.replace(/[\s.!]+/g, "");
    const p = t.split(/\n+/).filter(Boolean);
    el.innerHTML = `<div class="carte-rep"><p class="q">${e(fr(d.question || item.titre))}</p>${cle ? `<div class="cle${cle.length > 18 ? " moyen" : ""}">${ligne(cle)}</div>` : ""}
      ${seule ? "" : p.map(x => `<p class="t${!cle && t.length < 90 ? " gros" : ""}">${window.marquer(x, cle)}</p>`).join("")}</div>`;
  };
})();
