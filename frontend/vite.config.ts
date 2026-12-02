import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { viteExternalsPlugin } from 'vite-plugin-externals';

/** Provided at runtime by the InvenTree frontend on window; bundling them would split the React context. */
export const librariesProvidedByInvenTree: Record<string, string> = {
  react: 'React',
  'react-dom': 'ReactDOM',
  '@mantine/core': 'MantineCore',
  '@mantine/notifications': 'MantineNotifications',
};

const providedLibraryNames = Object.keys(librariesProvidedByInvenTree);

export default defineConfig({
  plugins: [react({ jsxRuntime: 'classic' }), viteExternalsPlugin(librariesProvidedByInvenTree)],
  esbuild: { jsx: 'preserve' },
  build: {
    target: 'esnext',
    cssCodeSplit: false,
    manifest: true,
    sourcemap: true,
    rollupOptions: {
      preserveEntrySignatures: 'exports-only',
      input: ['./src/ReceivePage.tsx', './src/PartFillPanel.tsx'],
      output: [
        {
          dir: '../bingoblin/static',
          entryFileNames: '[name].js',
          assetFileNames: 'assets/[name].[ext]',
          globals: librariesProvidedByInvenTree,
        },
        {
          dir: '../bingoblin/static',
          entryFileNames: '[name]-[hash].js',
          assetFileNames: 'assets/[name].[ext]',
          globals: librariesProvidedByInvenTree,
        },
      ],
      external: providedLibraryNames,
    },
  },
  optimizeDeps: { exclude: providedLibraryNames },
});
