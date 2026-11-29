import { defineConfig, mergeConfig } from 'vite';
import productionConfig from './vite.config';

export default mergeConfig(
  productionConfig,
  defineConfig({ server: { port: 5174, strictPort: true, cors: true } }),
);
