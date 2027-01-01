/* Saved-run removal. Separate from the translation work in index.html. */
(() => {
  'use strict';
  const table = document.getElementById('allRuns');
  if (!table) return;
  const stopped = new Set(['completed', 'failed', 'cancelled']);
  const pending = new Set();
  table.addEventListener('click', async event => {
    const button = event.target.closest('[data-delete-run]');
    if (!button || button.disabled) return;
    const id = button.dataset.deleteRun;
    if (!/^[a-f0-9]{32}$/.test(id) || pending.has(id)) return;
    if (!confirm('Permanently delete saved run ' + id.slice(0, 12) + '?\n\nThe run and its report will be removed. Imported datasets, archived strategies and exported files will be kept. This cannot be undone.')) return;
    pending.add(id); button.disabled = true;
    try {
      await api('/api/runs/' + encodeURIComponent(id), {method:'DELETE'});
      if (selectedRun === id) {
        selectedRun = null;
        document.getElementById('resultSummary').className = 'empty';
        document.getElementById('resultSummary').textContent = 'Select a completed run from the table below.';
        document.getElementById('robustnessDetail').className = 'empty';
        document.getElementById('robustnessDetail').textContent = 'No run selected.';
        candidateBankUi.runId = ''; candidateBankUi.bank = [];
      }
      if (activeRun === id) {
        activeRun = null;
        document.getElementById('queueBox').textContent = 'No active run.';
      }
      await loadRuns();
      toast('Saved run deleted');
    } catch (error) {
      toast(error.message || 'Could not delete this run');
      if (button.isConnected) button.disabled = false;
    } finally { pending.delete(id); }
  });
  // Event delegation also works after the run table is refreshed.
  const decorate = () => {
    for (const row of table.rows) {
      const button = row.querySelector('[data-delete-run]');
      if (button) button.disabled = pending.has(button.dataset.deleteRun) || !stopped.has(button.dataset.runStatus);
    }
  };
  new MutationObserver(decorate).observe(table, {childList:true, subtree:true});
  decorate();
})();
