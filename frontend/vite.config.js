import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 개발 중에는 Vite(5173)가 화면을 내주고, /api 요청은 Django(8000)로 넘긴다.
// 배포할 때는 `npm run build`로 만든 dist 폴더를 Django가 직접 내준다.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  build: { outDir: 'dist', emptyOutDir: true },
});
