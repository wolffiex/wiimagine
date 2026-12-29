import { basename, dirname, resolve } from 'node:path';
import { defineConfig, type EnvironmentModuleNode, type Plugin } from 'vite';

const gamesDir = resolve(import.meta.dirname, 'src/games');

/**
 * When a game, or something only games import, changes on disk, tell the page
 * which games to load again. The page and its controller connection stay up.
 * Files the runtime also uses fall through to Vite's normal page reload.
 */
function gameReload(): Plugin {
  return {
    name: 'game-reload',
    hotUpdate({ file, modules, timestamp }) {
      if (this.environment.name !== 'client') return;
      const games = new Set<string>();
      let outsideGames = false;
      const seen = new Set<EnvironmentModuleNode>();
      const visit = (mod: EnvironmentModuleNode) => {
        if (seen.has(mod)) return;
        seen.add(mod);
        if (mod.file && dirname(mod.file) === gamesDir) games.add(basename(mod.file, '.ts'));
        else if (mod.importers.size === 0) outsideGames = true;
        else mod.importers.forEach(visit);
      };
      if (dirname(file) === gamesDir) games.add(basename(file, '.ts'));
      else modules.forEach(visit);
      if (games.size === 0 || outsideGames) return;

      const invalidated = new Set<EnvironmentModuleNode>();
      for (const mod of modules) {
        this.environment.moduleGraph.invalidateModule(mod, invalidated, timestamp, true);
      }
      this.environment.hot.send('games:changed', { games: [...games] });
      return [];
    },
  };
}

export default defineConfig({
  plugins: [gameReload()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // The runtime shows compile errors itself, in text readable from a sofa.
    hmr: { overlay: false },
  },
  optimizeDeps: {
    // Bundled up front so that a new game importing them does not reload the page.
    include: [
      'three',
      'three/addons/geometries/RoundedBoxGeometry.js',
      'three/addons/utils/BufferGeometryUtils.js',
    ],
  },
});
