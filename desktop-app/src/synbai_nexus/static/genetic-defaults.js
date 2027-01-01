/* Keeps plan-locked genetic defaults and their explanatory copy aligned. */
(() => {
  const fixedCopy = 'Trial runs 10 islands × 75 individuals; Starter runs 10 islands × 100 individuals. Both use 40 generations and 70% crossover. Pro can adjust islands, population, generations and crossover. Evolution uses IS fitness; after search, all discovered candidates are evaluated and ranked by OOS net profit.';

  function alignGeneticCopy() {
    const summary = document.querySelector('#setupEvolution .footer-note');
    if (summary && summary.textContent !== fixedCopy) summary.textContent = fixedCopy;
    const note = document.getElementById('fixedGeneticNote');
    if (!note) return;
    const corrected = note.textContent
      .replace('Starter uses 10 islands × 100, 70% crossover.', 'Starter uses 10 islands × 100 × 40 generations, 70% crossover.')
      .replace('Trial uses 10 islands × 75, 70% crossover.', 'Trial uses 10 islands × 75 × 40 generations, 70% crossover.');
    if (note.textContent !== corrected) note.textContent = corrected;
  }

  alignGeneticCopy();
  new MutationObserver(alignGeneticCopy).observe(document.getElementById('setupEvolution') || document.body, {
    childList: true,
    characterData: true,
    subtree: true,
  });
})();
