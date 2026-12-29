// vite.config.ts
import { defineConfig } from "file:///home/sandbox/northstar-crm/crm_frontend/node_modules/vite/dist/node/index.js";
import react from "file:///home/sandbox/northstar-crm/crm_frontend/node_modules/@vitejs/plugin-react/dist/index.js";
import tailwindcss from "file:///home/sandbox/northstar-crm/crm_frontend/node_modules/@tailwindcss/vite/dist/index.mjs";
import path from "path";
var __vite_injected_original_dirname = "/home/sandbox/northstar-crm/crm_frontend";
var vite_config_default = defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": path.resolve(__vite_injected_original_dirname, "./src")
    }
  },
  build: {
    // The app shipped as one 1.35 MB chunk, so any change invalidated the
    // whole download. Split the parts that change for different reasons.
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
          data: [
            "@tanstack/react-query",
            "@tanstack/react-table",
            "axios",
            "zod",
            "react-hook-form",
            "@hookform/resolvers"
          ],
          editor: ["@tiptap/react", "@tiptap/starter-kit", "@tiptap/extension-link"]
        }
      }
    }
  }
});
export {
  vite_config_default as default
};
//# sourceMappingURL=data:application/json;base64,ewogICJ2ZXJzaW9uIjogMywKICAic291cmNlcyI6IFsidml0ZS5jb25maWcudHMiXSwKICAic291cmNlc0NvbnRlbnQiOiBbImNvbnN0IF9fdml0ZV9pbmplY3RlZF9vcmlnaW5hbF9kaXJuYW1lID0gXCIvaG9tZS9zYW5kYm94L25vcnRoc3Rhci1jcm0vY3JtX2Zyb250ZW5kXCI7Y29uc3QgX192aXRlX2luamVjdGVkX29yaWdpbmFsX2ZpbGVuYW1lID0gXCIvaG9tZS9zYW5kYm94L25vcnRoc3Rhci1jcm0vY3JtX2Zyb250ZW5kL3ZpdGUuY29uZmlnLnRzXCI7Y29uc3QgX192aXRlX2luamVjdGVkX29yaWdpbmFsX2ltcG9ydF9tZXRhX3VybCA9IFwiZmlsZTovLy9ob21lL3NhbmRib3gvbm9ydGhzdGFyLWNybS9jcm1fZnJvbnRlbmQvdml0ZS5jb25maWcudHNcIjtpbXBvcnQgeyBkZWZpbmVDb25maWcgfSBmcm9tICd2aXRlJ1xuaW1wb3J0IHJlYWN0IGZyb20gJ0B2aXRlanMvcGx1Z2luLXJlYWN0J1xuaW1wb3J0IHRhaWx3aW5kY3NzIGZyb20gJ0B0YWlsd2luZGNzcy92aXRlJ1xuaW1wb3J0IHBhdGggZnJvbSAncGF0aCdcblxuLy8gaHR0cHM6Ly92aXRlLmRldi9jb25maWcvXG5leHBvcnQgZGVmYXVsdCBkZWZpbmVDb25maWcoe1xuICBwbHVnaW5zOiBbcmVhY3QoKSwgdGFpbHdpbmRjc3MoKV0sXG4gIHJlc29sdmU6IHtcbiAgICBhbGlhczoge1xuICAgICAgJ0AnOiBwYXRoLnJlc29sdmUoX19kaXJuYW1lLCAnLi9zcmMnKSxcbiAgICB9LFxuICB9LFxuICBidWlsZDoge1xuICAgIC8vIFRoZSBhcHAgc2hpcHBlZCBhcyBvbmUgMS4zNSBNQiBjaHVuaywgc28gYW55IGNoYW5nZSBpbnZhbGlkYXRlZCB0aGVcbiAgICAvLyB3aG9sZSBkb3dubG9hZC4gU3BsaXQgdGhlIHBhcnRzIHRoYXQgY2hhbmdlIGZvciBkaWZmZXJlbnQgcmVhc29ucy5cbiAgICByb2xsdXBPcHRpb25zOiB7XG4gICAgICBvdXRwdXQ6IHtcbiAgICAgICAgbWFudWFsQ2h1bmtzOiB7XG4gICAgICAgICAgcmVhY3Q6IFsncmVhY3QnLCAncmVhY3QtZG9tJywgJ3JlYWN0LXJvdXRlci1kb20nXSxcbiAgICAgICAgICBkYXRhOiBbXG4gICAgICAgICAgICAnQHRhbnN0YWNrL3JlYWN0LXF1ZXJ5JyxcbiAgICAgICAgICAgICdAdGFuc3RhY2svcmVhY3QtdGFibGUnLFxuICAgICAgICAgICAgJ2F4aW9zJyxcbiAgICAgICAgICAgICd6b2QnLFxuICAgICAgICAgICAgJ3JlYWN0LWhvb2stZm9ybScsXG4gICAgICAgICAgICAnQGhvb2tmb3JtL3Jlc29sdmVycycsXG4gICAgICAgICAgXSxcbiAgICAgICAgICBlZGl0b3I6IFsnQHRpcHRhcC9yZWFjdCcsICdAdGlwdGFwL3N0YXJ0ZXIta2l0JywgJ0B0aXB0YXAvZXh0ZW5zaW9uLWxpbmsnXSxcbiAgICAgICAgfSxcbiAgICAgIH0sXG4gICAgfSxcbiAgfSxcbn0pXG4iXSwKICAibWFwcGluZ3MiOiAiO0FBQTBTLFNBQVMsb0JBQW9CO0FBQ3ZVLE9BQU8sV0FBVztBQUNsQixPQUFPLGlCQUFpQjtBQUN4QixPQUFPLFVBQVU7QUFIakIsSUFBTSxtQ0FBbUM7QUFNekMsSUFBTyxzQkFBUSxhQUFhO0FBQUEsRUFDMUIsU0FBUyxDQUFDLE1BQU0sR0FBRyxZQUFZLENBQUM7QUFBQSxFQUNoQyxTQUFTO0FBQUEsSUFDUCxPQUFPO0FBQUEsTUFDTCxLQUFLLEtBQUssUUFBUSxrQ0FBVyxPQUFPO0FBQUEsSUFDdEM7QUFBQSxFQUNGO0FBQUEsRUFDQSxPQUFPO0FBQUE7QUFBQTtBQUFBLElBR0wsZUFBZTtBQUFBLE1BQ2IsUUFBUTtBQUFBLFFBQ04sY0FBYztBQUFBLFVBQ1osT0FBTyxDQUFDLFNBQVMsYUFBYSxrQkFBa0I7QUFBQSxVQUNoRCxNQUFNO0FBQUEsWUFDSjtBQUFBLFlBQ0E7QUFBQSxZQUNBO0FBQUEsWUFDQTtBQUFBLFlBQ0E7QUFBQSxZQUNBO0FBQUEsVUFDRjtBQUFBLFVBQ0EsUUFBUSxDQUFDLGlCQUFpQix1QkFBdUIsd0JBQXdCO0FBQUEsUUFDM0U7QUFBQSxNQUNGO0FBQUEsSUFDRjtBQUFBLEVBQ0Y7QUFDRixDQUFDOyIsCiAgIm5hbWVzIjogW10KfQo=
