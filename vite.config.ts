import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
export default defineConfig({plugins:[react()], server:{proxy:{'/api':process.env.SHELLFIE_API_TARGET || 'http://127.0.0.1:8000'}}, test:{environment:'jsdom', setupFiles:['./frontend/test-setup.ts'], include:['frontend/**/*.test.ts*']}});
