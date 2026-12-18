import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';

const frontendDir = fileURLToPath(new URL('.', import.meta.url));
const rootDir = fileURLToPath(new URL('..', import.meta.url));

// The repository root holds the single gitignored .env file shared by backend,
// simulator and frontend tooling. Only VITE_* variables reach browser code.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, rootDir, '');
  const proxyTarget = env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000';
  const devPort = Number(env.VITE_DEV_PORT || 5173);
  const proxy = {
    '/api': {
      target: proxyTarget,
      changeOrigin: true,
    },
  };

  return {
    root: frontendDir,
    envDir: rootDir,
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: devPort,
      strictPort: false,
      proxy,
    },
    preview: {
      host: '127.0.0.1',
      port: 4173,
      proxy,
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
    },
    test: {
      environment: 'jsdom',
      setupFiles: './src/test/setup.ts',
      css: false,
      restoreMocks: true,
      clearMocks: true,
      include: ['src/**/*.test.{ts,tsx}'],
      // Page-level tests mount the whole routed app (lazy chunks, charts and
      // several mocked round-trips), which can exceed the 5 s default on CI.
      testTimeout: 15000,
      hookTimeout: 15000,
    },
  };
});
