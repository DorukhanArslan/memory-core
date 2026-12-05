const scalarOrder = (a,b) => Buffer.compare(Buffer.from(a),Buffer.from(b));

export async function lexical(op, input, witnesses, root) {
  const memory = name => root('extensions/memory-core/src/memory/' + name + '.ts');
  if (op === 'tokenization') return [...(await memory('tokenize')).prepareSimilarityText(input.text).tokens].sort(scalarOrder);
  if (op === 'bm25') {
    const rank = typeof input.rank === 'number' ? input.rank : ({nan:NaN,infinity:Infinity,'-infinity':-Infinity})[input.rank];
    return (await memory('keyword-query')).bm25RankToScore(rank);
  }
  if (op === 'fts-query') {
    const plan = (await memory('keyword-query')).planKeywordSearch({query:input.text,ftsTokenizer:'unicode61',canonicalVariants:true});
    if (!plan.matchQuery) return null;
    const store = {};
    const owner = await root('src/infra/database-engine/sqlite-full-text.ts');
    const match = owner.bindSqliteFullText(store).match({store,table:'chunks_fts',hiddenRank:true},plan.matchQuery);
    const parameters = match.toOperationNode().parameters.filter(node => node.kind === 'ValueNode');
    if (parameters.length !== 1 || typeof parameters[0].value !== 'string') throw Error('Unexpected SQLite MATCH transport');
    return parameters[0].value;
  }
  if (op === 'temporal-decay') return (await memory('temporal-decay')).applyTemporalDecayToHybridResults({
    results:input.results, nowMs:input.nowMs, temporalDecay:{enabled:input.enabled,halfLifeDays:input.halfLifeDays},
    sessionSourceMtimes:input.sessionSourceMtimes && new Map(Object.entries(input.sessionSourceMtimes)),
  });
  if (op === 'mmr') {
    if (!input.enabled) {
      // In this release the genuine hybrid entry point owns disabled selection.
      const vector = input.items.map((item,i) => ({...item,id:String(i),endLine:item.startLine,vectorScore:item.score}));
      const full = await (await memory('hybrid')).mergeHybridResults({vector,keyword:[],vectorWeight:1,textWeight:0,
        temporalDecay:{enabled:false,halfLifeDays:30},mmr:{enabled:false,lambda:input.lambda}});
      witnesses.push({owner:'mergeHybridResults',vector,full});
      return full.map(row => Object.fromEntries(Object.keys(input.items[0]).map(key => [key,row[key]])));
    }
    return (await memory('mmr')).applyMMRToHybridResults(input.items,input.lambda);
  }
  throw Error('Unsupported operation ' + op);
}
