import {defineConfig} from 'vite';

export default defineConfig({
  base: './',
  worker: {format: 'es', rolldownOptions: {external: ['../runtime/mml/bridge.js'], makeAbsoluteExternalsRelative: false}},
  server: {fs: {strict: true, allow: ['.']}},
});
