// Bundles entry-zodal-view-state.js into ../../annals/data/ui/vendor/zodal-view-state.min.js: the
// saved-view store, and the one selection every list on the page uses (#217: @zodal/core's
// Selection, acture/selection's planning).
// Run by build.sh (after npm install). zod exports every locale behind one
// `export * as locales`, which no bundler can drop: only English is kept, which is all the
// page shows (zod's own default), and the bundle is a third of the size.
import * as esbuild from 'esbuild';
import { createRequire } from 'node:module';
import path from 'node:path';

const require = createRequire(import.meta.url);
const here = path.dirname(new URL(import.meta.url).pathname);
const out = path.join(here, '..', '..', 'annals', 'data', 'ui', 'vendor', 'zodal-view-state.min.js');
const zodDir = path.dirname(require.resolve('zod/package.json'));
const english = path.join(zodDir, 'v4', 'locales', 'en.js');
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
// read from node_modules: @zodal/ui does not export its package.json
const version = (name) => JSON.parse(readFileSync(path.join(here, 'node_modules', name, 'package.json'), 'utf8')).version;

// one @zodal/core: the one @zodal/ui was built against (nested under it when the top-level
// pin, kept for @zodal/store-http, differs), so defineCollection and the store agree
const uiDir = path.join(here, 'node_modules', '@zodal', 'ui');
const nestedCore = path.join(uiDir, 'node_modules', '@zodal', 'core');
const oneCore = {
  name: 'one-zodal-core',
  setup(build) {
    build.onResolve({ filter: /^@zodal\/core$/ }, () => {
      const dir = existsSync(nestedCore) ? nestedCore : path.join(here, 'node_modules', '@zodal', 'core');
      return { path: path.join(dir, 'dist', 'index.js') };
    });
  },
};

const onlyEnglish = {
  name: 'zod-only-english',
  setup(build) {
    build.onResolve({ filter: /locales[\\/]index\.js$/ }, (args) =>
      args.importer.startsWith(zodDir) ? { path: 'zod-locales', namespace: 'zod-english' } : undefined);
    build.onLoad({ filter: /.*/, namespace: 'zod-english' }, () => ({
      contents: `export { default as en } from ${JSON.stringify(english)};`,
      resolveDir: here,
    }));
  },
};

await esbuild.build({
  entryPoints: [path.join(here, 'entry-zodal-view-state.js')],
  bundle: true,
  minify: true,
  format: 'iife',
  globalName: 'ZodalViewState',
  target: 'es2019',
  outfile: out,
  plugins: [oneCore, onlyEnglish],
  banner: { js: `/* @zodal/ui ${version('@zodal/ui')} and @zodal/core ${existsSync(nestedCore) ? version('@zodal/ui/node_modules/@zodal/core') : version('@zodal/core')} (zodal, Copyright 2026 Thor Whalen, Apache-2.0), acture/selection ${version('acture')} (Apache-2.0), zod ${version('zod')} (MIT, English only); bundled for annals by misc/vendor/build.sh */` },
});

// the licences of what the bundle holds, beside it (Apache-2.0 asks for the NOTICE too)
const licences = [
  ['@zodal/ui and @zodal/core', path.join(uiDir, 'NOTICE'), path.join(uiDir, 'LICENSE')],
  ['acture', null, path.join(here, 'node_modules', 'acture', 'LICENSE')],
  ['zod', null, path.join(zodDir, 'LICENSE')],
].map(([name, notice, licence]) => [
  `==== ${name} ====`,
  notice && existsSync(notice) ? readFileSync(notice, 'utf8').trim() : null,
  readFileSync(licence, 'utf8').trim(),
].filter(Boolean).join('\n\n'));
writeFileSync(out.replace(/\.min\.js$/, '.LICENSES.txt'), licences.join('\n\n') + '\n');
