import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Dev: proxy API and boundary files to the FastAPI backend
const api = 'http://localhost:8000';
export default defineConfig({
  plugins: [react()],
  build: { outDir: 'dist' },
  server: { port: 5173, proxy: { '/api': api, '/geo': api } },
});
