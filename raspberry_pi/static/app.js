(function () {
  "use strict";

  const canvas = document.getElementById("mission-canvas");
  const ctx = canvas.getContext("2d");

  const btnDemarrer = document.getElementById("btn-demarrer");
  const btnAbandonner = document.getElementById("btn-abandonner");
  const formParametres = document.getElementById("form-parametres");
  const configError = document.getElementById("config-error");
  const resultatBanner = document.getElementById("resultat-banner");

  const pillBle = document.getElementById("pill-ble");
  const pillEtat = document.getElementById("pill-etat");
  const pillDanger = document.getElementById("pill-danger");

  const telAlt = document.getElementById("tel-alt");
  const telPos = document.getElementById("tel-pos");
  const telVy = document.getElementById("tel-vy");
  const telVx = document.getElementById("tel-vx");
  const telRoll = document.getElementById("tel-roll");
  const telScore = document.getElementById("tel-score");
  const telFuelTxt = document.getElementById("tel-fuel-txt");
  const telFuelFill = document.getElementById("tel-fuel-fill");
  const activeParamsSummary = document.getElementById("active-params-summary");
  const historyTbody = document.getElementById("history-tbody");
  const historyCount = document.getElementById("history-count");

  const btnRollLeft = document.getElementById("btn-roll-left");
  const btnRollZero = document.getElementById("btn-roll-zero");
  const btnRollRight = document.getElementById("btn-roll-right");
  const btnThruster = document.getElementById("btn-thruster");

  const LIBELLES_ETAT = {
    inactif: ["État : Inactif", "pill pill-muted"],
    en_cours: ["État : En vol", "pill pill-info"],
    reussi: ["État : Réussi", "pill pill-ok"],
    echec: ["État : Échec", "pill pill-danger"],
    abandon: ["État : Abandonné", "pill pill-warn"],
  };

  const LIBELLES_DANGER = {
    0: ["Alerte : Nominal", "pill pill-ok"],
    1: ["Alerte : Vitesse/Sol!", "pill pill-danger"],
    2: ["Alerte : Carburant <= 20%", "pill pill-warn"],
    3: ["Alerte : Limite zone!", "pill pill-warn"],
  };

  let dernierEtat = null;
  let etatPrecedent = null;
  let manualRoll = 0;
  let manualThruster = false;

  const ETOILES = Array.from({ length: 45 }, (_, idx) => ({
    x: ((idx * 173) % 820) + 10,
    y: ((idx * 97) % 360) + 10,
    r: (idx % 3 === 0) ? 1.6 : 1.0,
  }));

  function lireParametresForm() {
    const fd = new FormData(formParametres);
    const params = {};
    for (const [cle, val] of fd.entries()) {
      params[cle] = parseFloat(val);
    }
    return params;
  }

  async function envoyerCommandeManuelle() {
    if (!dernierEtat || dernierEtat.etat !== "en_cours") {
      return;
    }
    try {
      await fetch("/api/commande", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ roll: manualRoll, thruster: manualThruster }),
      });
    } catch (_) {

    }
  }

  function dessinerScene(etatObj) {
    const w = canvas.width;
    const h = canvas.height;
    const padX = 48;
    const padTop = 34;
    const groundY = h - 46;
    const zoneW = w - padX * 2;
    const zoneH = groundY - padTop;
    const hauteurMax = (etatObj.parametres && etatObj.parametres.hauteur_max) || 140;

    const toPxX = (x) => padX + ((x + 50) / 100) * zoneW;
    const toPxY = (y) => groundY - (Math.max(0, y) / hauteurMax) * zoneH;


    ctx.fillStyle = "#030712";
    ctx.fillRect(0, 0, w, h);

    ctx.fillStyle = "rgba(226, 232, 240, 0.55)";
    for (const s of ETOILES) {
      ctx.beginPath();
      ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2);
      ctx.fill();
    }


    ctx.strokeStyle = "rgba(38, 52, 79, 0.55)";
    ctx.lineWidth = 1;
    for (let gx = -40; gx <= 40; gx += 20) {
      const px = toPxX(gx);
      ctx.beginPath();
      ctx.moveTo(px, padTop);
      ctx.lineTo(px, groundY);
      ctx.stroke();
    }


    ctx.strokeStyle = "rgba(245, 158, 11, 0.45)";
    ctx.setLineDash([6, 5]);
    ctx.strokeRect(padX, padTop, zoneW, zoneH);
    ctx.setLineDash([]);


    ctx.fillStyle = "#1e293b";
    ctx.fillRect(0, groundY, w, h - groundY);
    ctx.strokeStyle = "#64748b";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(0, groundY);
    ctx.lineTo(w, groundY);
    ctx.stroke();


    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px monospace";
    ctx.textAlign = "center";
    for (let gx = -50; gx <= 50; gx += 25) {
      ctx.fillText(`${gx}m`, toPxX(gx), groundY + 18);
    }


    const ciblePx = toPxX(etatObj.cible_x || 0);
    ctx.strokeStyle = "#10b981";
    ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(ciblePx - 18, groundY);
    ctx.lineTo(ciblePx + 18, groundY);
    ctx.stroke();

    ctx.fillStyle = "#10b981";
    ctx.beginPath();
    ctx.arc(ciblePx, groundY - 6, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillText(`CIBLE (${etatObj.cible_x.toFixed(1)}m)`, ciblePx, groundY + 34);


    const traj = etatObj.trajectoire || [];
    if (traj.length > 1) {
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2;
      ctx.beginPath();
      traj.forEach(([tx, ty], i) => {
        const px = toPxX(tx);
        const py = toPxY(ty);
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
    }


    const nav = etatObj.navette;
    const nx = toPxX(nav.x);
    const ny = toPxY(nav.y);
    const rad = (nav.roll * Math.PI) / 180;

    ctx.save();
    ctx.translate(nx, ny);
    ctx.rotate(rad);


    if (nav.thruster) {
      ctx.fillStyle = "#f59e0b";
      ctx.beginPath();
      ctx.moveTo(-6, 11);
      ctx.lineTo(0, 26 + (Date.now() % 8));
      ctx.lineTo(6, 11);
      ctx.closePath();
      ctx.fill();
    }


    ctx.fillStyle = etatObj.etat === "echec" ? "#ef4444" : "#e2e8f0";
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(0, -14);
    ctx.lineTo(10, 9);
    ctx.lineTo(-10, 9);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();


    ctx.strokeStyle = "#94a3b8";
    ctx.beginPath();
    ctx.moveTo(-7, 9);
    ctx.lineTo(-12, 14);
    ctx.moveTo(7, 9);
    ctx.lineTo(12, 14);
    ctx.stroke();

    ctx.restore();
  }

  function mettreAJourUI(etatObj) {
    dernierEtat = etatObj;


    pillBle.textContent = etatObj.ble_connecte ? "BLE : ESP32 Connecté" : "BLE : Hors ligne";
    pillBle.className = etatObj.ble_connecte ? "pill pill-ok" : "pill pill-muted";

    const [txtEtat, clsEtat] = LIBELLES_ETAT[etatObj.etat] || LIBELLES_ETAT.inactif;
    pillEtat.textContent = txtEtat;
    pillEtat.className = clsEtat;

    const [txtDanger, clsDanger] = LIBELLES_DANGER[etatObj.danger] || LIBELLES_DANGER[0];
    pillDanger.textContent = txtDanger;
    pillDanger.className = clsDanger;

    btnAbandonner.disabled = etatObj.etat !== "en_cours";


    if (etatObj.etat === "reussi") {
      resultatBanner.textContent = `ATTERRISSAGE RÉUSSI — Score : ${etatObj.score.toFixed(2)} m`;
      resultatBanner.className = "resultat-banner ok";
    } else if (etatObj.etat === "echec") {
      resultatBanner.textContent = `ÉCHEC : ${etatObj.resultat}`;
      resultatBanner.className = "resultat-banner echec";
    } else if (etatObj.etat === "abandon") {
      resultatBanner.textContent = `MISSION ABANDONNÉE`;
      resultatBanner.className = "resultat-banner abandon";
    } else {
      resultatBanner.className = "resultat-banner hidden";
    }


    const nav = etatObj.navette;
    telAlt.textContent = `${nav.y.toFixed(1)} m`;
    telPos.textContent = `${nav.x.toFixed(1)} / ${etatObj.cible_x.toFixed(1)} m`;
    telVy.textContent = `${nav.vy.toFixed(2)} m/s`;
    telVx.textContent = `${nav.vx.toFixed(2)} m/s`;
    telRoll.textContent = `${nav.roll.toFixed(1)}°`;
    telScore.textContent = etatObj.score !== null ? `${etatObj.score.toFixed(2)} m` : "—";

    telFuelTxt.textContent = `${nav.carburant_pct.toFixed(1)}% (${nav.carburant.toFixed(1)})`;
    telFuelFill.style.width = `${nav.carburant_pct}%`;
    telFuelFill.className = nav.carburant_pct <= 20 ? "fuel-fill low" : "fuel-fill";

    const p = etatObj.parametres;
    activeParamsSummary.textContent =
      `g=${p.gravite} m/s² | poussée=${p.poussee_max} | seuil=${p.vitesse_seuil_atterrissage} m/s | ` +
      `Y0=${p.hauteur_depart}m (max ${p.hauteur_max}m) | frein=${p.taux_ralentissement_horiz}`;

    dessinerScene(etatObj);

    if (etatPrecedent === "en_cours" && etatObj.etat !== "en_cours") {
      manualThruster = false;
      btnThruster.classList.remove("active");
      chargerHistorique();
    }
    etatPrecedent = etatObj.etat;
  }

  async function chargerHistorique() {
    try {
      const resp = await fetch("/api/historique");
      if (!resp.ok) return;
      const data = await resp.json();
      const missions = data.missions || [];
      historyCount.textContent = `${missions.length} mission(s)`;

      if (missions.length === 0) {
        historyTbody.innerHTML =
          '<tr><td colspan="8" class="empty-cell">Aucune mission terminée pour le moment.</td></tr>';
        return;
      }

      historyTbody.innerHTML = missions
        .map((m) => {
          const scoreTxt = m.score !== null && m.score !== undefined ? `${Number(m.score).toFixed(2)} m` : "—";
          const badgeCls =
            m.etat === "reussi"
              ? "pill pill-ok"
              : m.etat === "abandon"
              ? "pill pill-warn"
              : "pill pill-danger";
          const badgeLbl =
            m.etat === "reussi" ? "Réussi" : m.etat === "abandon" ? "Abandon" : "Échec";
          return `<tr>
            <td class="mono">${m.timestamp || ""}</td>
            <td><span class="${badgeCls}">${badgeLbl}</span></td>
            <td class="mono">${scoreTxt}</td>
            <td class="mono">${Number(m.cible_x).toFixed(1)} / ${Number(m.position_finale_x).toFixed(1)} m</td>
            <td class="mono">${Number(m.vitesse_impact_vy).toFixed(2)} m/s</td>
            <td class="mono">${Number(m.carburant_pct).toFixed(1)}%</td>
            <td class="mono">${Number(m.duree_s).toFixed(1)} s</td>
            <td>${m.resultat || ""}</td>
          </tr>`;
        })
        .join("");
    } catch (_) {

    }
  }

  async function rafraichirEtat() {
    try {
      const resp = await fetch("/api/etat");
      if (resp.ok) {
        const etatObj = await resp.json();
        mettreAJourUI(etatObj);
      }
    } catch (_) {

    }
  }

  btnDemarrer.addEventListener("click", async () => {
    configError.classList.add("hidden");
    manualRoll = 0;
    manualThruster = false;
    btnThruster.classList.remove("active");
    const params = lireParametresForm();

    try {
      const resp = await fetch("/api/demarrer", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
      });
      const data = await resp.json();
      if (!resp.ok) {
        configError.textContent = data.erreur || "Paramètres invalides.";
        configError.classList.remove("hidden");
        return;
      }
      mettreAJourUI(data);
    } catch (_) {
      configError.textContent = "Erreur de communication avec le serveur Flask.";
      configError.classList.remove("hidden");
    }
  });

  btnAbandonner.addEventListener("click", async () => {
    try {
      const resp = await fetch("/api/abandonner", { method: "POST" });
      if (resp.ok) {
        const data = await resp.json();
        mettreAJourUI(data);
        chargerHistorique();
      }
    } catch (_) {

    }
  });


  btnRollLeft.addEventListener("click", () => {
    manualRoll = Math.max(-60, manualRoll - 10);
    envoyerCommandeManuelle();
  });
  btnRollZero.addEventListener("click", () => {
    manualRoll = 0;
    envoyerCommandeManuelle();
  });
  btnRollRight.addEventListener("click", () => {
    manualRoll = Math.min(60, manualRoll + 10);
    envoyerCommandeManuelle();
  });

  const activerThruster = (actif) => {
    manualThruster = actif;
    btnThruster.classList.toggle("active", actif);
    envoyerCommandeManuelle();
  };

  btnThruster.addEventListener("mousedown", () => activerThruster(true));
  btnThruster.addEventListener("mouseup", () => activerThruster(false));
  btnThruster.addEventListener("mouseleave", () => {
    if (manualThruster) activerThruster(false);
  });
  btnThruster.addEventListener("touchstart", (e) => {
    e.preventDefault();
    activerThruster(true);
  });
  btnThruster.addEventListener("touchend", () => activerThruster(false));


  window.addEventListener("keydown", (e) => {
    if (e.target && ["INPUT", "TEXTAREA"].includes(e.target.tagName)) return;
    if (!dernierEtat || dernierEtat.etat !== "en_cours") return;

    if (e.key === "ArrowLeft" || e.key.toLowerCase() === "a") {
      e.preventDefault();
      manualRoll = Math.max(-60, manualRoll - 10);
      envoyerCommandeManuelle();
    } else if (e.key === "ArrowRight" || e.key.toLowerCase() === "d") {
      e.preventDefault();
      manualRoll = Math.min(60, manualRoll + 10);
      envoyerCommandeManuelle();
    } else if (e.key.toLowerCase() === "r") {
      manualRoll = 0;
      envoyerCommandeManuelle();
    } else if (e.code === "Space") {
      e.preventDefault();
      if (!manualThruster) activerThruster(true);
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.code === "Space" && manualThruster) {
      activerThruster(false);
    }
  });

  rafraichirEtat();
  chargerHistorique();
  setInterval(rafraichirEtat, 100);
})();
