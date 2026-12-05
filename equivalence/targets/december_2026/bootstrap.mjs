export async function bootstrap(input, fromRelease) {
  const {n: buildBootstrapContextFiles, i: resolveBootstrapMaxChars, a: resolveBootstrapTotalMaxChars} =
    await fromRelease('bootstrap-DBooy4av.mjs');
  const {r: buildBootstrapInjectionStats, t: analyzeBootstrapBudget, n: buildBootstrapBudgetState, i: buildBootstrapPromptWarningNotice} =
    await fromRelease('bootstrap-budget-DY4aZQJP.mjs');
  if (input.kind === 'stats') return {stats: buildBootstrapInjectionStats({bootstrapFiles: input.files, injectedFiles: input.injectedFiles})};
  const maxChars = input.maxChars ?? resolveBootstrapMaxChars();
  const totalMaxChars = input.totalMaxChars ?? Math.max(maxChars, resolveBootstrapTotalMaxChars());
  const messages = [];
  const files = buildBootstrapContextFiles(input.files, {maxChars, totalMaxChars, warn: message => messages.push(message)});
  const stats = buildBootstrapInjectionStats({bootstrapFiles: input.files, injectedFiles: files});
  const analysis = analyzeBootstrapBudget({files: stats, bootstrapMaxChars: maxChars, bootstrapTotalMaxChars: totalMaxChars, nearLimitRatio: input.nearLimitRatio});
  const config = {agents: {defaults: {bootstrapMaxChars: maxChars, bootstrapTotalMaxChars: totalMaxChars}}};
  const warningTransitions = [];
  let previous;
  for (const step of input.warningSteps ?? [{mode:'always'}]) {
    // December's normal warning owner always emits the truncation notice. It no longer accepts a mode or a max-files limit.
    const {bootstrapPromptWarning: warning} = buildBootstrapBudgetState({
      config, files: stats, previousSignature: step.usePrevious && previous ? previous.signature : step.previousSignature,
      seenSignatures: step.useSeen && previous ? previous.warningSignaturesSeen : step.seenSignatures,
    });
    warningTransitions.push({...warning, signature: warning.signature ?? null, notice: buildBootstrapPromptWarningNotice(warning.lines) ?? null});
    previous = warning;
  }
  return {files, warnings: messages, stats, analysis, warningTransitions};
}
