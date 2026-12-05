// Execute real versioned TypeScript owners. Bare package imports resolve against the installed release.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { registerHooks } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';

export function install(sourceCheckout, installedPackage) {
  const sourceDir = fs.realpathSync(sourceCheckout);
  const packageDir = fs.realpathSync(installedPackage);
  const dependencyDir = path.dirname(packageDir);
  const releaseParent = pathToFileURL(path.join(packageDir, 'openclaw.mjs')).href;
  const belongs = (base, name) => name.startsWith(base + path.sep);
  const sources = new Map();
  const installed = new Map();
  const sha = bytes => createHash('sha256').update(bytes).digest('hex');
  const root = p => import(pathToFileURL(path.join(sourceDir,p)).href);
  Object.defineProperty(globalThis, 'fetch', {value: async () => {throw Error('Network unavailable in comparison')}});
  const configPath = path.join(sourceDir, 'tsconfig.json');
  const configBytes = fs.readFileSync(configPath);
  const aliases = JSON.parse(configBytes).compilerOptions.paths;
  function privateWorkspace(specifier) {
    const scoped = /^(@openclaw\/([a-z][a-z0-9-]*))(?:\/([a-z0-9/-]+))?$/.exec(specifier);
    if (!scoped) return;
    const [, name, directory, subpath] = scoped;
    const manifest = `packages/${directory}/package.json`;
    if (!fs.existsSync(path.join(sourceDir,manifest))) return;
    const bytes = fs.readFileSync(path.join(sourceDir, manifest));
    const pkg = JSON.parse(bytes);
    if (!pkg.private || pkg.name !== name) return;
    const entry = pkg.exports?.[subpath ? './' + subpath : '.'];
    const output = typeof entry === 'string' ? entry : entry?.import ?? entry?.default;
    const target = aliases[specifier];
    if (!Array.isArray(target) || target.length !== 1 || typeof output !== 'string') return;
    const relative = target[0].replace(/^\.\//,'');
    const stem = relative.slice(`packages/${directory}/src/`.length, -3);
    if (!relative.startsWith(`packages/${directory}/src/`) || !relative.endsWith('.ts') ||
        !/^[a-z0-9-]+(?:\/[a-z0-9-]+)*$/.test(stem) || output !== './dist/' + stem + '.mjs') return;
    sources.set('tsconfig.json',sha(configBytes));
    sources.set(manifest,sha(bytes));
    return pathToFileURL(path.join(sourceDir,relative)).href;
  }
  registerHooks({
    resolve(specifier, context, next) {
      const from = context.parentURL?.startsWith('file:') && fileURLToPath(context.parentURL);
      if (from && belongs(sourceDir,from)) {
        if (specifier.startsWith('.') && specifier.endsWith('.js')) {
          const ts = new URL(specifier.slice(0,-3) + '.ts', context.parentURL);
          if (fs.existsSync(ts)) return {shortCircuit:true,url:ts.href};
        }
        if (!specifier.startsWith('.') && !specifier.startsWith('node:') && !specifier.startsWith('file:')) {
          const mapped = privateWorkspace(specifier);
          if (mapped) return {shortCircuit:true,url:mapped};
          return next(specifier, {...context, parentURL:releaseParent});
        }
      }
      return next(specifier, context);
    },
    load(url, context, next) {
      if (url.startsWith('file:')) {
        const p = fs.realpathSync(fileURLToPath(url));
        const base = belongs(sourceDir,p) ? sourceDir : belongs(dependencyDir,p) ? dependencyDir : null;
        if (!base) throw Error('Module escapes allowed roots: ' + p);
        const target = base === sourceDir ? sources : installed;
        const rel = path.relative(base,p);
        if (!target.has(rel)) target.set(rel,sha(fs.readFileSync(p)));
      } else if (!url.startsWith('node:')) throw Error('Unsupported module: ' + url);
      return next(url,context);
    }
  });

  return {importReference:root, sources, installed};
}
