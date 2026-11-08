/* Interactions de présentation uniquement. Les données sont celles du PDF.
   Aucun accès médical, consentement ou résultat d'intégrité n'est calculé ici. */
(() => {
  const viewport = document.querySelector('.page-viewport');
  const canvas = document.querySelector('.page-canvas');
  function resize() {
    const scale = Math.min(1, document.documentElement.clientWidth / 1440);
    if (canvas) canvas.style.transform = `scale(${scale})`;
    if (viewport) { viewport.style.height = `${900 * scale}px`; viewport.style.width = `${1440 * scale}px`; viewport.style.margin = '0 auto'; }
  }
  resize(); window.addEventListener('resize', resize);
  const announce = text => { const node = document.getElementById('status-announcement'); if (node) node.textContent = text; };
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); announce('Copié.'); }
    catch (_) {
      const area = document.createElement('textarea'); area.value = text;
      area.style.cssText = 'position:fixed;left:-9999px;top:0';
      document.body.appendChild(area); area.select();
      const ok = document.execCommand('copy'); area.remove();
      announce(ok ? 'Copié.' : 'Copie indisponible dans ce navigateur.');
    }
  }
  function download(name, content, type) {
    const ref = URL.createObjectURL(new Blob([content], { type }));
    const link = document.createElement('a'); link.href = ref; link.download = name;
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(ref), 1000);
  }
  const jsonText = `{
  "resourceType": "Bundle", "type": "collection",
  "entry": [
    { "resource": {
      "resourceType": "Patient", "id": "PAT-0001",
      "name": [{"family": "El Idrissi", "given": ["Salma"]}]
    }},
    { "resource": {
      "resourceType": "Observation", "id": "OBS-0001",
      "status": "final",
      "code": {"text": "Hémoglobine"},
      "subject": {"reference": "Patient/PAT-0001"},
      "effectiveDateTime": "2026-10-02",
      "valueQuantity": {"value": 13.2, "unit": "g/dL"}
    }}
  ]
}`;
  const csvRows = [
    ['Date','Heure','Professionnel','Donnée consultée','Consentement utilisé','Résultat','Motif'],
    ['05/10/2026','11:06','Dr Samir Alami','Rapport diagnostique','#C-0042','Autorisé',''],
    ['05/10/2026','10:18','Dr Samir Alami','Ordonnance','#C-0042','Autorisé',''],
    ['05/10/2026','09:42','Dr Samir Alami','Analyse biologique','#C-0042','Autorisé',''],
    ['04/10/2026','09:03','Dr Nadia El Idrissi','Imagerie médicale','#C-0035','Refusé','Consentement expiré'],
    ['03/10/2026','18:47','Dr Mehdi Alaoui','Ordonnance','#C-0038','Autorisé',''],
    ['02/10/2026','08:21','Dr Hajar Bennani','Analyse biologique','#C-0039','Autorisé','']
  ];
  document.addEventListener('click', event => {
    const control = event.target.closest('[data-action]'); if (!control) return;
    switch (control.dataset.action) {
      case 'copy': copy(control.dataset.copy); break;
      case 'copy-json': copy(jsonText); break;
      case 'download-json': download('ConsentMed_apercu_FHIR.json', jsonText, 'application/fhir+json;charset=utf-8'); break;
      case 'download-csv': {
        const csv = csvRows.map(row => row.map(value => '"' + value.replaceAll('"','""') + '"').join(';')).join('\r\n');
        download('ConsentMed_historique_apercu.csv', '\uFEFF' + csv, 'text/csv;charset=utf-8'); break;
      }
      case 'reset-profile': document.getElementById('profil-formulaire')?.reset(); break;
    }
  });
  // Only demonstration forms are blocked. Real POST forms are submitted to Django.
  document.querySelectorAll('form').forEach(form => {
    if (form.method.toLowerCase() !== 'post') {
      form.addEventListener('submit', event => event.preventDefault());
    }
  });
})();
