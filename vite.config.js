import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const proxy = { '/api/sales': 'http://127.0.0.1:8000' };

export default defineConfig({
  plugins: [react()],
  optimizeDeps: { entries: ['index.html'] },
  server: { proxy },
  preview: { proxy },
});
