import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Giao diện được Electron mở từ file (dist/index.html), nên đường dẫn tài nguyên phải tương đối.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: { outDir: 'dist', emptyOutDir: true, target: 'chrome140' },
  server: { port: 5199, strictPort: true },
});
