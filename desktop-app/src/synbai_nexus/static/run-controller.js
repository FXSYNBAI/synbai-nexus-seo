/* Queue a run first; its detailed report is available only after the worker ends. */
(() => {
  const start = document.getElementById('startRun');
  if (!start) return;

  start.onclick = async () => {
    start.disabled = true;
    goto('live');
    $('#liveBadge').textContent = 'QUEUED';
    $('#liveRunId').textContent = 'Starting local search…';
    $('#feedStatus').textContent = 'READING';
    $('#optStatus').textContent = 'QUEUED';
    $('#oosStatus').textContent = 'LOCKED';
    $('#mcStatus').textContent = 'WAITING';
    $('#progressBar').style.width = '3%';
    $('#terminal').innerHTML = '&gt; validating dataset<br>&gt; queuing local research worker';
    $('#queueBox').textContent = 'Strategy search is starting…';
    try {
      const queued = await api('/api/runs', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(runRequest()),
      });
      activeRun = queued.run_id;
      selectedRun = queued.run_id;
      $('#liveRunId').textContent = queued.run_id.slice(0, 12);
      $('#liveBadge').textContent = 'RUNNING';
      $('#queueBox').textContent = `Run ${queued.run_id.slice(0, 12)} is running locally…`;
      window.snLiveCockpit?.attach(queued.run_id);
      await loadRuns();
    } catch (error) {
      $('#liveBadge').textContent = 'FAILED';
      $('#optStatus').textContent = 'FAILED';
      $('#oosStatus').textContent = 'NOT RUN';
      $('#mcStatus').textContent = 'NOT RUN';
      $('#terminal').innerHTML += '<br>&gt; ERROR: ' + esc(error.message);
      $('#queueBox').textContent = 'Run could not start: ' + error.message;
      toast(error.message);
    } finally {
      start.disabled = false;
    }
  };
})();
